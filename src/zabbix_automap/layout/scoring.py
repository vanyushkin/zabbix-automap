"""GeometryScorer — single-number quality oracle for LayoutResult.

Reads ScoringGeometry (icons + label rects + polylines + canvas dims) and
returns (score, Metrics) where score is lower-is-better. Used by every
LayoutSearchStrategy iteration.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from zabbix_automap.contracts.layout import Geometry
from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    LabelBox,
    Metrics,
    ScoreWeights,
    ScoringGeometry,
)


@dataclass
class GeometryScorer:
    weights: ScoreWeights
    canvas: CanvasTarget

    def score(
        self,
        sg: ScoringGeometry,
    ) -> tuple[float, Metrics]:
        # ``canvas_growth_ratio`` is anchored to the *target* canvas area
        # (``self.canvas.width * self.canvas.height``), not to a per-search
        # self-baseline. Anchoring to a first-iteration baseline made wide
        # initial layouts set the reference, with the result that every
        # subsequent (smaller) candidate registered as "shrinkage" — search
        # then had no compactness pressure. Target-anchored growth makes
        # excessive horizontal stretching immediately expensive (F-10).
        crossings = _count_crossings(sg.polylines)
        overlap = _label_overlap(sg.label_rects, sg.polylines)
        target = self.canvas.aspect_ratio
        ratio = sg.aspect
        deviation = max(0.0, abs(ratio - target) - self.canvas.aspect_tolerance)
        target_area = max(1, self.canvas.width * self.canvas.height)
        growth = sg.area / target_area
        over_cap = (growth - 1.0) > self.weights.canvas_hard_cap
        if over_cap:
            metrics = Metrics(
                crossings=crossings,
                label_overlap_px=overlap,
                canvas_aspect=ratio,
                aspect_deviation=deviation,
                canvas_growth_ratio=growth,
                over_hard_cap=True,
            )
            return math.inf, metrics
        growth_over_budget = max(0.0, growth - 1.0 - self.weights.canvas_growth_budget)
        score = (
            self.weights.crossings * crossings
            + self.weights.label_overlap * overlap
            + self.weights.aspect_penalty * deviation
            + self.weights.canvas_growth * growth_over_budget
        )
        metrics = Metrics(
            crossings=crossings,
            label_overlap_px=overlap,
            canvas_aspect=ratio,
            aspect_deviation=deviation,
            canvas_growth_ratio=growth,
            over_hard_cap=False,
        )
        return score, metrics


# ── helpers ────────────────────────────────────────────────────────────


def _count_crossings(
    polys: tuple[tuple[tuple[int, int], ...], ...],
) -> int:
    """Pairwise segment-intersection over all polylines.

    Pairs of segments belonging to the same polyline are skipped (no
    self-crossing). Mirror of measure_score._count_pairwise_crossings.
    """
    segs: list[tuple[int, tuple[int, int], tuple[int, int]]] = []
    for idx, poly in enumerate(polys):
        for a, b in zip(poly, poly[1:], strict=False):
            segs.append((idx, a, b))
    count = 0
    for i, sa in enumerate(segs):
        for sb in segs[i + 1 :]:
            if sa[0] == sb[0]:
                continue
            if _segments_cross(sa[1], sa[2], sb[1], sb[2]):
                count += 1
    return count


def _segments_cross(
    a1: tuple[int, int],
    a2: tuple[int, int],
    b1: tuple[int, int],
    b2: tuple[int, int],
) -> bool:
    def ccw(p: tuple[int, int], q: tuple[int, int], r: tuple[int, int]) -> int:
        return (r[1] - p[1]) * (q[0] - p[0]) - (q[1] - p[1]) * (r[0] - p[0])

    d1 = ccw(b1, b2, a1)
    d2 = ccw(b1, b2, a2)
    d3 = ccw(a1, a2, b1)
    d4 = ccw(a1, a2, b2)
    return ((d2 < 0 < d1) or (d1 < 0 < d2)) and ((d4 < 0 < d3) or (d3 < 0 < d4))


def _label_overlap(
    labels: tuple[LabelBox, ...],
    polys: tuple[tuple[tuple[int, int], ...], ...],
) -> int:
    """Sum of pixel² overlap across the 3 monitored collision types."""
    total = 0
    # label × label (host_label × host_label and link_label × link_label)
    for i, a in enumerate(labels):
        for b in labels[i + 1 :]:
            if a.kind == "container_label" or b.kind == "container_label":
                continue
            total += _rect_overlap(a.rect, b.rect)
    # host_label / link_label × link_polyline
    for label in labels:
        if label.kind == "container_label":
            continue
        for poly in polys:
            for s, t in zip(poly, poly[1:], strict=False):
                if _segment_intersects_rect(s, t, label.rect):
                    total += _segment_in_rect_pixels(s, t, label.rect)
    return total


def _rect_overlap(a: Geometry, b: Geometry) -> int:
    ox = max(0, min(a.x + a.width, b.x + b.width) - max(a.x, b.x))
    oy = max(0, min(a.y + a.height, b.y + b.height) - max(a.y, b.y))
    return ox * oy


def _segment_intersects_rect(
    s: tuple[int, int],
    t: tuple[int, int],
    rect: Geometry,
) -> bool:
    """Liang–Barsky-style: segment crosses or lies inside the rect."""
    x_min, y_min = rect.x, rect.y
    x_max, y_max = rect.x + rect.width, rect.y + rect.height
    # Trivial accept: an endpoint is inside.
    for px, py in (s, t):
        if x_min <= px <= x_max and y_min <= py <= y_max:
            return True
    # Reject if both points are strictly on the same outside side.
    if max(s[0], t[0]) < x_min or min(s[0], t[0]) > x_max:
        return False
    return not (max(s[1], t[1]) < y_min or min(s[1], t[1]) > y_max)


def _segment_in_rect_pixels(
    s: tuple[int, int],
    t: tuple[int, int],
    rect: Geometry,
) -> int:
    """Approximate: clip segment to rect and treat its bbox as the overlap.

    Pure horizontal/vertical segments have a zero-thickness clipped bbox,
    so each dimension is clamped to >= 1 px (treat the line as 1 px thick).
    """
    x_min, y_min = rect.x, rect.y
    x_max, y_max = rect.x + rect.width, rect.y + rect.height
    cx_lo = max(min(s[0], t[0]), x_min)
    cx_hi = min(max(s[0], t[0]), x_max)
    cy_lo = max(min(s[1], t[1]), y_min)
    cy_hi = min(max(s[1], t[1]), y_max)
    dx = cx_hi - cx_lo
    dy = cy_hi - cy_lo
    if dx < 0 or dy < 0:
        return 0
    return max(1, dx) * max(1, dy)
