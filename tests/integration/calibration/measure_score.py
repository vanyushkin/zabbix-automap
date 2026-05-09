"""Metric extraction + scoring for the M9 calibration loop.

Pure functions; no I/O. Run against an SVG string (typically from
``page.content()`` in a Playwright visual test) and return a
deterministic Metrics snapshot. The score function combines
overlap/crossings with a budgeted canvas-growth penalty, so iterative
parameter tuning has a single comparable number per run.

**KNOWN LIMITATION — overlap detection from raw SVG.** Zabbix sysmap
bakes element labels into the per-icon raster ``<image
xlink:href="imgstore.php?iconid=...">`` PNGs server-side. They do NOT
appear as ``<text>`` or rect-bounded label groups in the rendered
SVG, so this regex-based extractor reports ``overlap_pixel_area=0``
for production Zabbix output. Future M9 iterations that need
overlap signal must hook into the existing visual-test
``page.evaluate(_JS_GEOMETRY)`` machinery (which gets bounding rects
post-layout from the browser) and write a JSON sidecar — see the
TODO in ``run_sweep.py``. Crossings + canvas remain reliable.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

W_OVERLAP = 1.0  # per pixel of label overlap
W_CROSS = 1000.0  # per crossing
W_CANVAS = 5000.0  # per unit of growth-over-budget
CANVAS_GROWTH_BUDGET = 0.30
CANVAS_HARD_CAP = 0.60


@dataclass(frozen=True)
class Metrics:
    canvas_area: int
    overlap_pixel_area: int
    crossing_count: int


def extract_metrics_from_svg(svg: str) -> Metrics:
    """Parse rect/polyline geometry from inline SVG and return Metrics."""
    canvas_w, canvas_h = _canvas_size(svg)
    label_rects = _label_rects(svg)
    overlap = _sum_pairwise_overlap(label_rects)
    polylines = _polylines(svg)
    crossings = _count_pairwise_crossings(polylines)
    return Metrics(
        canvas_area=canvas_w * canvas_h,
        overlap_pixel_area=overlap,
        crossing_count=crossings,
    )


def score(
    metrics: Metrics,
    *,
    baseline: Metrics,
    w_overlap: float = W_OVERLAP,
    w_cross: float = W_CROSS,
    w_canvas: float = W_CANVAS,
    growth_budget: float = CANVAS_GROWTH_BUDGET,
    hard_cap: float = CANVAS_HARD_CAP,
) -> float:
    """Lower-is-better aggregate score.

    Returns ``math.inf`` when canvas growth exceeds ``hard_cap``: such
    iterations are rejected outright.
    """
    # Defensive: undefined ratio when baseline is empty → no canvas penalty.
    growth_ratio = 1.0 if baseline.canvas_area == 0 else metrics.canvas_area / baseline.canvas_area
    if growth_ratio - 1.0 > hard_cap:
        return math.inf
    growth_over_budget = max(0.0, growth_ratio - 1.0 - growth_budget)
    return (
        w_overlap * metrics.overlap_pixel_area
        + w_cross * metrics.crossing_count
        + w_canvas * growth_over_budget
    )


# ── private helpers ──────────────────────────────────────────────────────


def _canvas_size(svg: str) -> tuple[int, int]:
    m = re.search(r"<svg[^>]*\bwidth=['\"](\d+)['\"][^>]*\bheight=['\"](\d+)['\"]", svg)
    if not m:
        return 0, 0
    return int(m.group(1)), int(m.group(2))


_RECT_RE = re.compile(
    r"<rect\b[^>]*?\bx=['\"](-?\d+)['\"][^>]*?\by=['\"](-?\d+)['\"]"
    r"[^>]*?\bwidth=['\"](-?\d+)['\"][^>]*?\bheight=['\"](-?\d+)['\"]",
    re.DOTALL,
)


def _label_rects(svg: str) -> list[tuple[int, int, int, int]]:
    """Return (x, y, w, h) rects belonging to selement labels.

    A rect counts as a label rect when it appears inside any ``<g>``
    whose attribute string contains ``selement-label``. This handles
    both ``class="selement-label"`` and ``data-class="selement-label"``
    variants Zabbix may emit across versions.
    """
    rects: list[tuple[int, int, int, int]] = []
    for group_match in re.finditer(r"<g[^>]*selement-label[^>]*>(.*?)</g>", svg, re.DOTALL):
        for rm in _RECT_RE.finditer(group_match.group(1)):
            x, y, w, h = (int(rm.group(i)) for i in (1, 2, 3, 4))
            rects.append((x, y, w, h))
    return rects


def _sum_pairwise_overlap(rects: list[tuple[int, int, int, int]]) -> int:
    total = 0
    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            total += _rect_overlap(rects[i], rects[j])
    return total


def _rect_overlap(
    a: tuple[int, int, int, int],
    b: tuple[int, int, int, int],
) -> int:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    overlap_w = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    overlap_h = max(0, min(ay + ah, by + bh) - max(ay, by))
    return overlap_w * overlap_h


_LINE_RE = re.compile(
    r"<line\b[^>]*?\bx1=['\"](-?\d+)['\"]"
    r"[^>]*?\by1=['\"](-?\d+)['\"]"
    r"[^>]*?\bx2=['\"](-?\d+)['\"]"
    r"[^>]*?\by2=['\"](-?\d+)['\"]",
    re.DOTALL,
)


def _polylines(svg: str) -> list[list[tuple[int, int]]]:
    """Extract link geometries.

    Zabbix sysmap renders each link as a single ``<line x1 y1 x2 y2>``
    element (one segment per link). Some other renderers may emit
    ``<polyline points="...">``; both forms are accepted. A single
    ``<line>`` becomes a 2-point polyline.
    """
    polys: list[list[tuple[int, int]]] = []
    for m in _LINE_RE.finditer(svg):
        x1, y1, x2, y2 = (int(m.group(i)) for i in (1, 2, 3, 4))
        polys.append([(x1, y1), (x2, y2)])
    for m in re.finditer(r"<polyline\b[^>]*\bpoints=['\"]([^'\"]+)['\"]", svg):
        pts: list[tuple[int, int]] = []
        for token in m.group(1).split():
            xy = token.split(",")
            if len(xy) == 2:
                try:
                    pts.append((int(xy[0]), int(xy[1])))
                except ValueError:
                    continue
        if len(pts) >= 2:
            polys.append(pts)
    return polys


def _count_pairwise_crossings(polys: list[list[tuple[int, int]]]) -> int:
    """Count how many pairs of polyline segments visibly cross.

    Pairs from the same polyline are skipped (no self-crossing count).
    """
    segs: list[tuple[int, tuple[int, int], tuple[int, int]]] = []
    for poly_idx, poly in enumerate(polys):
        for i in range(len(poly) - 1):
            segs.append((poly_idx, poly[i], poly[i + 1]))
    count = 0
    for i in range(len(segs)):
        for j in range(i + 1, len(segs)):
            if segs[i][0] == segs[j][0]:
                continue
            if _segments_cross(segs[i][1], segs[i][2], segs[j][1], segs[j][2]):
                count += 1
    return count


def _segments_cross(
    a1: tuple[int, int],
    a2: tuple[int, int],
    b1: tuple[int, int],
    b2: tuple[int, int],
) -> bool:
    """Standard 2D segment-intersection test."""

    def ccw(
        p: tuple[int, int],
        q: tuple[int, int],
        r: tuple[int, int],
    ) -> int:
        return (r[1] - p[1]) * (q[0] - p[0]) - (q[1] - p[1]) * (r[0] - p[0])

    d1 = ccw(b1, b2, a1)
    d2 = ccw(b1, b2, a2)
    d3 = ccw(a1, a2, b1)
    d4 = ccw(a1, a2, b2)
    return ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and (
        (d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)
    )
