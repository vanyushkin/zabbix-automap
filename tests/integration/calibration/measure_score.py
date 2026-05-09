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

# Mirrors :class:`zabbix_automap.contracts.scoring.ScoreWeights` defaults.
# Kept in sync manually because the calibration script reads SVG output
# (browser-rendered) while the production scorer reads the ScoringGeometry
# typed contract; the *weights* must match so calibration scores compare
# directly to production scores.
W_OVERLAP = 1.0  # per pixel of label overlap
W_CROSS = 200.0  # per crossing — F-16: lowered (X useful but not dominant)
W_EDGE_OVERLAP = 50.0  # per pixel of co-linear edge overlap (F-16)
W_CANVAS = 5000.0  # per unit of growth-over-budget
CANVAS_GROWTH_BUDGET = 0.30
CANVAS_HARD_CAP = 0.60
EDGE_OVERLAP_ANGLE_TOL_DEG = 5.0
EDGE_OVERLAP_DIST_TOL_PX = 4.0


@dataclass(frozen=True)
class Metrics:
    """Geometry metrics captured from one rendered map for calibration sweeps."""

    canvas_area: int
    overlap_pixel_area: int
    crossing_count: int
    edge_overlap_px: int = 0


def extract_metrics_from_svg(svg: str) -> Metrics:
    """Parse rect/polyline geometry from inline SVG and return Metrics."""
    canvas_w, canvas_h = _canvas_size(svg)
    label_rects = _label_rects(svg)
    overlap = _sum_pairwise_overlap(label_rects)
    polylines = _polylines(svg)
    crossings = _count_pairwise_crossings(polylines)
    edge_overlap = _sum_pairwise_edge_overlap(
        polylines,
        angle_tol_deg=EDGE_OVERLAP_ANGLE_TOL_DEG,
        dist_tol_px=EDGE_OVERLAP_DIST_TOL_PX,
    )
    return Metrics(
        canvas_area=canvas_w * canvas_h,
        overlap_pixel_area=overlap,
        crossing_count=crossings,
        edge_overlap_px=edge_overlap,
    )


def score(
    metrics: Metrics,
    *,
    baseline: Metrics,
    w_overlap: float = W_OVERLAP,
    w_cross: float = W_CROSS,
    w_edge_overlap: float = W_EDGE_OVERLAP,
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
        + w_edge_overlap * metrics.edge_overlap_px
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
    for i, a in enumerate(rects):
        for b in rects[i + 1 :]:
            total += _rect_overlap(a, b)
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
        for a, b in zip(poly, poly[1:], strict=False):
            segs.append((poly_idx, a, b))
    count = 0
    for i, seg_a in enumerate(segs):
        for seg_b in segs[i + 1 :]:
            if seg_a[0] == seg_b[0]:
                continue
            if _segments_cross(seg_a[1], seg_a[2], seg_b[1], seg_b[2]):
                count += 1
    return count


def _sum_pairwise_edge_overlap(
    polys: list[list[tuple[int, int]]],
    *,
    angle_tol_deg: float,
    dist_tol_px: float,
) -> int:
    """Mirrors :func:`zabbix_automap.layout.scoring._edge_overlap` for SVG.

    Sum of co-linear overlap length (px) across pairs of segments
    belonging to *different* polylines (F-16).
    """
    segs: list[tuple[int, tuple[int, int], tuple[int, int]]] = []
    for poly_idx, poly in enumerate(polys):
        for a, b in zip(poly, poly[1:], strict=False):
            if a == b:
                continue
            segs.append((poly_idx, a, b))
    sin_tol = math.sin(math.radians(angle_tol_deg))
    total = 0.0
    for i, sa in enumerate(segs):
        for sb in segs[i + 1 :]:
            if sa[0] == sb[0]:
                continue
            total += _pair_collinear_overlap(
                sa[1], sa[2], sb[1], sb[2], sin_tol=sin_tol, dist_tol=dist_tol_px
            )
    return int(total)


def _pair_collinear_overlap(
    a1: tuple[int, int],
    a2: tuple[int, int],
    b1: tuple[int, int],
    b2: tuple[int, int],
    *,
    sin_tol: float,
    dist_tol: float,
) -> float:
    vax, vay = a2[0] - a1[0], a2[1] - a1[1]
    vbx, vby = b2[0] - b1[0], b2[1] - b1[1]
    la2 = vax * vax + vay * vay
    lb2 = vbx * vbx + vby * vby
    if la2 == 0 or lb2 == 0:
        return 0.0
    la = math.sqrt(la2)
    lb = math.sqrt(lb2)
    cross_mag = abs(vax * vby - vay * vbx)
    if cross_mag > sin_tol * la * lb:
        return 0.0
    dx, dy = b1[0] - a1[0], b1[1] - a1[1]
    perp = abs(vax * dy - vay * dx) / la
    if perp > dist_tol:
        return 0.0
    inv_la2 = 1.0 / la2
    t_b1 = (dx * vax + dy * vay) * inv_la2
    dx2, dy2 = b2[0] - a1[0], b2[1] - a1[1]
    t_b2 = (dx2 * vax + dy2 * vay) * inv_la2
    t_lo = max(0.0, min(t_b1, t_b2))
    t_hi = min(1.0, max(t_b1, t_b2))
    if t_hi <= t_lo:
        return 0.0
    return (t_hi - t_lo) * la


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
    return ((d2 < 0 < d1) or (d1 < 0 < d2)) and ((d4 < 0 < d3) or (d3 < 0 < d4))
