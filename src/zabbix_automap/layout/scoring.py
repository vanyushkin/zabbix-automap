"""GeometryScorer — single-number quality oracle for LayoutResult.

Reads ScoringGeometry (icons + label rects + polylines + canvas dims) and
returns (score, Metrics, ObjectiveVector) where score is lower-is-better
and objectives.total() == score by construction. Used by every
LayoutSearchStrategy iteration.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from zabbix_automap.contracts.layout import Geometry
from zabbix_automap.contracts.pareto import ObjectiveVector
from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    LabelBox,
    Metrics,
    ScoreWeights,
    ScoringGeometry,
)
from zabbix_automap.contracts.topology import HierarchyNode, NodeType, TopologyTree

_LEAF_TYPES: frozenset[NodeType] = frozenset(
    {
        NodeType.HOST,
        NodeType.GATEWAY,
        NodeType.INTERNET,
        NodeType.LOCALNET,
        NodeType.REFERENCE,
    }
)

GrowthReference = Literal["target", "iteration_baseline"]


@dataclass(frozen=True, slots=True)
class _AxisInputs:
    """Raw metric values extracted from ScoringGeometry/tree for one scoring call.

    Separates measurement (what the geometry looks like) from weighted scoring
    (how much each measurement costs). Returned by ``GeometryScorer._compute_axis_inputs``
    and consumed by ``GeometryScorer.score``.
    """

    crossings: int
    host_ov: int
    link_ov: int
    edge_ov: int
    container_lbl_ov: int
    container_borders: int
    icon_lbl_ov: int
    parent_fill_dev: float
    child_overflow_area: float
    host_outside_count: int
    ratio: float
    deviation: float
    cluster_aspect_dev_sum: float
    growth: float
    scale_below_floor: float


@dataclass
class GeometryScorer:
    """Scores a ``ScoringGeometry`` against ``ScoreWeights`` (lower is better)."""

    weights: ScoreWeights
    canvas: CanvasTarget
    growth_reference: GrowthReference = "target"

    def score(
        self,
        sg: ScoringGeometry,
        baseline: ScoringGeometry | None = None,
        tree: TopologyTree | None = None,
    ) -> tuple[float, Metrics, ObjectiveVector]:
        """Compute score + metrics + objectives for a candidate ScoringGeometry.

        ``canvas_growth`` is measured against either the target canvas
        (``growth_reference='target'`` — default, suitable for
        ``fit_to_screen`` per-client maps where the canvas is a fixed
        viewport) or against an explicit ``baseline`` ScoringGeometry
        passed by the caller (``growth_reference='iteration_baseline'``
        — suitable for ``fit_to_content`` admin/unscoped maps where the
        canvas is content-driven and dwarfing the target by many ×
        is normal).

        When ``growth_reference='iteration_baseline'`` and ``baseline``
        is None (the very first iteration of a search), growth is
        computed against ``sg`` itself, yielding 1.0 — i.e. the first
        sample sets the reference and incurs no penalty.

        ``tree`` is an optional ``TopologyTree`` with geometry already
        assigned (post-layout). When provided, the G2 overflow metrics
        (``child_overflow_parent_area``, ``host_outside_container_count``)
        are computed from the tree geometry. When ``None`` both metrics
        default to 0 (backward-compatible with call sites that don't pass
        a tree).

        Returns a triple ``(score, metrics, objectives)`` where
        ``objectives.total() == score`` by construction. For over-cap
        candidates (``score == math.inf``), ``objectives.canvas_fit ==
        math.inf`` so the identity holds.
        """
        inp = self._compute_axis_inputs(sg, baseline, tree)

        link_clarity = (
            self.weights.crossings * inp.crossings + self.weights.edge_overlap * inp.edge_ov
        )
        label_clarity = (
            self.weights.host_label_overlap * inp.host_ov
            + self.weights.link_label_overlap * inp.link_ov
            + self.weights.container_label_overlap * inp.container_lbl_ov
            + self.weights.icon_label_overlap * inp.icon_lbl_ov
        )
        container_respect = (
            self.weights.container_border_cross * inp.container_borders
            + self.weights.child_overflow_penalty * inp.child_overflow_area
            + self.weights.host_outside_container_penalty * inp.host_outside_count
        )

        over_cap = (inp.growth - 1.0) > self.weights.canvas_hard_cap
        if over_cap:
            canvas_fit: float = math.inf
        else:
            growth_over_budget = max(0.0, inp.growth - 1.0 - self.weights.canvas_growth_budget)
            canvas_fit = (
                self.weights.aspect_penalty * inp.deviation
                + self.weights.canvas_growth * growth_over_budget
                + self.weights.cluster_aspect_penalty * inp.cluster_aspect_dev_sum
                + self.weights.parent_fill_penalty * inp.parent_fill_dev  # C2
                + self.weights.scale_floor_penalty * inp.scale_below_floor  # G5
            )

        total = link_clarity + label_clarity + container_respect + canvas_fit
        metrics = Metrics(
            crossings=inp.crossings,
            host_label_overlap_px=inp.host_ov,
            link_label_overlap_px=inp.link_ov,
            canvas_aspect=inp.ratio,
            aspect_deviation=inp.deviation,
            canvas_growth_ratio=inp.growth,
            edge_overlap_px=inp.edge_ov,
            container_label_overlap_px=inp.container_lbl_ov,
            container_border_crossings=inp.container_borders,
            over_hard_cap=over_cap,
            cluster_aspect_deviation_sum=inp.cluster_aspect_dev_sum,
            icon_label_overlap_px=inp.icon_lbl_ov,
            parent_fill_deviation_sum=inp.parent_fill_dev,
            child_overflow_parent_area=inp.child_overflow_area,
            host_outside_container_count=inp.host_outside_count,
            scale_below_floor=inp.scale_below_floor,
        )
        objectives = ObjectiveVector(
            link_clarity=link_clarity,
            label_clarity=label_clarity,
            container_respect=container_respect,
            canvas_fit=canvas_fit,
        )
        return total, metrics, objectives

    def _compute_axis_inputs(
        self,
        sg: ScoringGeometry,
        baseline: ScoringGeometry | None,
        tree: TopologyTree | None,
    ) -> _AxisInputs:
        """Extract raw metric values from ``sg`` / ``baseline`` / ``tree`` and
        measurement-tolerance fields from ``self.weights`` into an ``_AxisInputs`` bundle.

        Separates measurement from weighted scoring so ``score()`` stays concise and
        ``_AxisInputs`` is independently testable.
        """
        crossings = _count_crossings(sg.polylines)
        host_ov, link_ov = _label_overlap_split(sg.label_rects, sg.polylines)
        edge_ov = _edge_overlap(
            sg.polylines,
            angle_tol_deg=self.weights.edge_overlap_angle_tol_deg,
            dist_tol_px=self.weights.edge_overlap_dist_tol_px,
        )
        # F-19: container-label-on-polyline overlap (lines crossing the
        # title-band rectangle of any non-root container).
        container_lbl_ov = _container_label_polyline_overlap(sg.label_rects, sg.polylines)
        # F-19: count link segments that traverse an unrelated container's
        # body. "Unrelated" = neither segment endpoint is inside the
        # container, so the segment passes straight through visually
        # without legitimate purpose.
        container_borders = _container_border_crossings(sg.polylines, sg.container_rects)
        # B2: icon × label overlap — catches cloud/gateway icons sitting on
        # top of neighbour host-label areas (missed by label×polyline test).
        icon_lbl_ov = _icon_label_overlap(sg.icon_rects, sg.label_rects)
        # C2: per-parent fill deviation — dead-zone area inside qualifying containers.
        parent_fill_dev = _parent_fill_deviation_sum(sg.parent_children_rects)
        # G2: element-position overflow metrics (computed from tree geometry when available).
        child_overflow_area = _child_overflow_parent_area(tree) if tree is not None else 0.0
        host_outside_count = _host_outside_container_count(tree) if tree is not None else 0
        target = self.canvas.aspect_ratio
        ratio = sg.aspect
        deviation = max(0.0, abs(ratio - target) - self.canvas.aspect_tolerance)
        cluster_aspect_dev_sum = _cluster_aspect_deviation_sum(
            sg.aspect_qualifying_container_rects,
            target_ratio=target,
            tolerance=self.canvas.aspect_tolerance,
        )

        if self.growth_reference == "iteration_baseline":
            reference_area = max(1, baseline.area if baseline is not None else sg.area)
        else:  # "target"
            reference_area = max(1, self.canvas.width * self.canvas.height)

        growth = sg.area / reference_area
        # G5: penalise layouts where scale < 0.5 (icons overlap their padding — unreadable).
        scale_below_floor = max(0.0, 0.5 - sg.layout_scale)

        return _AxisInputs(
            crossings=crossings,
            host_ov=host_ov,
            link_ov=link_ov,
            edge_ov=edge_ov,
            container_lbl_ov=container_lbl_ov,
            container_borders=container_borders,
            icon_lbl_ov=icon_lbl_ov,
            parent_fill_dev=parent_fill_dev,
            child_overflow_area=child_overflow_area,
            host_outside_count=host_outside_count,
            ratio=ratio,
            deviation=deviation,
            cluster_aspect_dev_sum=cluster_aspect_dev_sum,
            growth=growth,
            scale_below_floor=scale_below_floor,
        )


# ── helpers ────────────────────────────────────────────────────────────


def _count_crossings(
    polys: tuple[tuple[tuple[int, int], ...], ...],
) -> int:
    """Pairwise segment-intersection over all polylines.

    Pairs of segments belonging to the same polyline are skipped (no
    self-crossing).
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


def _edge_overlap(
    polys: tuple[tuple[tuple[int, int], ...], ...],
    *,
    angle_tol_deg: float,
    dist_tol_px: float,
) -> int:
    """Sum of co-linear overlap length (px) across pairs of segments.

    Two segments overlap co-linearly when (a) their direction vectors
    are parallel within ``angle_tol_deg`` and (b) the perpendicular
    distance between them is within ``dist_tol_px``. The contribution
    is the projection-overlap length (i.e. how much of segment B's
    length, projected onto segment A's axis, lies inside segment A).

    Pairs from the same polyline are skipped (mirrors
    ``_count_crossings``); adjacent chain segments meeting at a bend
    are perpendicular by construction so this filter is mainly a
    defence against future routers that emit straight multi-segment
    chains. F-16.
    """
    segs: list[tuple[int, tuple[int, int], tuple[int, int]]] = []
    for idx, poly in enumerate(polys):
        for a, b in zip(poly, poly[1:], strict=False):
            if a == b:
                continue
            segs.append((idx, a, b))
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
    """Co-linear overlap length between two segments. 0 if not parallel
    within tolerance OR perp distance > dist_tol OR projection disjoint."""
    vax, vay = a2[0] - a1[0], a2[1] - a1[1]
    vbx, vby = b2[0] - b1[0], b2[1] - b1[1]
    la2 = vax * vax + vay * vay
    lb2 = vbx * vbx + vby * vby
    if la2 == 0 or lb2 == 0:
        return 0.0
    la = math.sqrt(la2)
    lb = math.sqrt(lb2)
    # |sin(angle)| via cross-product magnitude / (|va| |vb|)
    cross_mag = abs(vax * vby - vay * vbx)
    if cross_mag > sin_tol * la * lb:
        return 0.0
    # Perpendicular distance from b1 to the infinite line through a1 a2
    # = |va × (b1 - a1)| / |va|
    dx, dy = b1[0] - a1[0], b1[1] - a1[1]
    perp = abs(vax * dy - vay * dx) / la
    if perp > dist_tol:
        return 0.0
    # Project b1 and b2 onto a's parametric axis (t in [0, 1] = inside A).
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
    def ccw(p: tuple[int, int], q: tuple[int, int], r: tuple[int, int]) -> int:
        return (r[1] - p[1]) * (q[0] - p[0]) - (q[1] - p[1]) * (r[0] - p[0])

    d1 = ccw(b1, b2, a1)
    d2 = ccw(b1, b2, a2)
    d3 = ccw(a1, a2, b1)
    d4 = ccw(a1, a2, b2)
    return ((d2 < 0 < d1) or (d1 < 0 < d2)) and ((d4 < 0 < d3) or (d3 < 0 < d4))


def _label_overlap_split(
    labels: tuple[LabelBox, ...],
    polys: tuple[tuple[tuple[int, int], ...], ...],
) -> tuple[int, int]:
    """Return (host_label_overlap_px, link_label_overlap_px).

    Container labels are excluded from both totals.
    Mixed pairs (host_label × link_label) are charged to host — the more
    conservative choice, since host labels tend to be closer to icons and
    already carry the bulk of crowding risk.
    """
    host_total = 0
    link_total = 0
    # label × label
    for i, a in enumerate(labels):
        for b in labels[i + 1 :]:
            if a.kind == "container_label" or b.kind == "container_label":
                continue
            ov = _rect_overlap(a.rect, b.rect)
            if a.kind == "host_label" and b.kind == "host_label":
                host_total += ov
            elif a.kind == "link_label" and b.kind == "link_label":
                link_total += ov
            else:
                # mixed pair (host_label × link_label): charge to host
                host_total += ov
    # label × polyline — distributed by label kind
    for label in labels:
        if label.kind == "container_label":
            continue
        for poly in polys:
            for s, t in zip(poly, poly[1:], strict=False):
                if _segment_intersects_rect(s, t, label.rect):
                    px = _segment_in_rect_pixels(s, t, label.rect)
                    if label.kind == "host_label":
                        host_total += px
                    elif label.kind == "link_label":
                        link_total += px
    return host_total, link_total


def _icon_label_overlap(
    icons: tuple[Geometry, ...],
    labels: tuple[LabelBox, ...],
) -> int:
    """Sum of pixel² overlap between icon rects and non-container label rects."""
    total = 0
    for icon in icons:
        for label in labels:
            if label.kind == "container_label":
                continue
            total += _rect_overlap(icon, label.rect)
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


def _container_label_polyline_overlap(
    labels: tuple[LabelBox, ...],
    polys: tuple[tuple[tuple[int, int], ...], ...],
) -> int:
    """F-19: pixel² overlap of routed segments crossing container titles.

    Mirrors the existing host_label/link_label × polyline test in
    ``_label_overlap_split`` but specifically targets ``container_label`` boxes
    (which the legacy code excludes). Lines crossing a container's title
    band visually obscure the title, hurting readability.
    """
    total = 0
    for label in labels:
        if label.kind != "container_label":
            continue
        for poly in polys:
            for s, t in zip(poly, poly[1:], strict=False):
                if _segment_intersects_rect(s, t, label.rect):
                    total += _segment_in_rect_pixels(s, t, label.rect)
    return total


def _container_border_crossings(
    polys: tuple[tuple[tuple[int, int], ...], ...],
    container_rects: tuple[Geometry, ...],
) -> int:
    """F-19: count segments that pass straight through an unrelated container.

    A segment "crosses" a container when it intersects the container's
    rectangle but neither of its endpoints is inside that rectangle —
    i.e. the segment enters one side and exits the other. Segments that
    end inside the container (host inside the container talking outwards,
    or vice versa) are exempt: they have a legitimate reason to touch
    the border.
    """
    if not container_rects:
        return 0
    count = 0
    for poly in polys:
        for s, t in zip(poly, poly[1:], strict=False):
            for rect in container_rects:
                if _point_in_rect(s, rect) or _point_in_rect(t, rect):
                    continue
                if _segment_intersects_rect(s, t, rect):
                    count += 1
    return count


def _point_in_rect(p: tuple[int, int], rect: Geometry) -> bool:
    return rect.x <= p[0] <= rect.x + rect.width and rect.y <= p[1] <= rect.y + rect.height


def _parent_fill_deviation_sum(
    parents_and_children: tuple[tuple[Geometry, tuple[Geometry, ...]], ...],
) -> float:
    """Sum of (1 - tight_bbox(children)_area / parent_inner_area) per parent.

    Quantifies per-parent dead-zone area for containers with children. Zero
    means children pack tight against parent boundaries; 1.0 means children
    occupy zero area. Negative values (children exceed parent — shouldn't
    happen but guarded) clip to 0.
    """
    total = 0.0
    for parent, children in parents_and_children:
        if not children:
            continue
        parent_area = parent.width * parent.height
        if parent_area <= 0:
            continue
        x0 = min(c.x for c in children)
        y0 = min(c.y for c in children)
        x1 = max(c.x + c.width for c in children)
        y1 = max(c.y + c.height for c in children)
        bbox_area = max(0, x1 - x0) * max(0, y1 - y0)
        deviation = 1.0 - (bbox_area / parent_area)
        total += max(0.0, deviation)
    return total


def _cluster_aspect_deviation_sum(
    rects: tuple[Geometry, ...],
    *,
    target_ratio: float,
    tolerance: float,
) -> float:
    """Sum max(0, |aspect - target| - tolerance) over qualifying container rects.

    Skips zero-height rects defensively (no divide-by-zero). Per-rect deviation
    is clamped to >= 0.
    """
    total = 0.0
    for rect in rects:
        if rect.height <= 0:
            continue
        rect_aspect = rect.width / rect.height
        deviation = max(0.0, abs(rect_aspect - target_ratio) - tolerance)
        total += deviation
    return total


def _child_overflow_parent_area(tree: TopologyTree) -> float:
    """G2: sum of px² area by which each child's rect extends beyond its direct parent's rect.

    Zero when all children fit inside parents. Non-zero indicates a layout geometry
    bug where a child container is placed past its parent's edge. Used as a hard
    penalty: any value > 0 is a signal for investigation, not calibration.
    """
    total = 0.0

    def _walk(node: HierarchyNode) -> None:
        nonlocal total
        if node.geometry is None:
            return
        for child in node.children:
            if child.geometry is None:
                continue
            cx = child.geometry.x
            cy = child.geometry.y
            cr = cx + child.geometry.width
            cb = cy + child.geometry.height
            px = node.geometry.x
            py = node.geometry.y
            pr = px + node.geometry.width
            pb = py + node.geometry.height
            # Overflow in each dimension (right, left, bottom, top)
            overflow_right = max(0, cr - pr)
            overflow_left = max(0, px - cx)
            overflow_bottom = max(0, cb - pb)
            overflow_top = max(0, py - cy)
            # Horizontal overflow area: overflow_width × child.height
            h_overflow = overflow_right + overflow_left
            v_overflow = overflow_bottom + overflow_top
            if h_overflow > 0 or v_overflow > 0:
                # Use the bounding rectangle of the overflow slice as the area proxy.
                # Horizontal slice: h_overflow × child.height
                # Vertical slice: child.width × v_overflow
                # (corners counted once — conservative approximation)
                total += float(h_overflow * child.geometry.height)
                total += float(v_overflow * child.geometry.width)
            _walk(child)

    _walk(tree.root)
    return total


def _host_outside_container_count(tree: TopologyTree) -> int:
    """G2: count of host/leaf elements whose center lies outside every container.

    Hosts that live directly under the root with no container ancestor are exempt
    (a container-free tree has no containment hierarchy to violate). Only counts
    elements that should conceptually be inside a container — i.e. when containers
    exist in the tree and the element's center is past every container's boundary.
    """
    containers: list[HierarchyNode] = []

    def _collect_containers(node: HierarchyNode) -> None:
        if node.geometry is None:
            return
        if node.node_type == NodeType.CONTAINER:
            containers.append(node)
        for child in node.children:
            _collect_containers(child)

    _collect_containers(tree.root)
    if not containers:
        return 0

    count = 0

    def _check(node: HierarchyNode) -> None:
        nonlocal count
        if node.geometry is None:
            return
        if node.node_type in _LEAF_TYPES:
            cx = node.geometry.x + node.geometry.width // 2
            cy = node.geometry.y + node.geometry.height // 2
            inside_any = any(
                ct.geometry is not None
                and ct.geometry.x <= cx <= ct.geometry.x + ct.geometry.width
                and ct.geometry.y <= cy <= ct.geometry.y + ct.geometry.height
                for ct in containers
            )
            if not inside_any:
                count += 1
        for child in node.children:
            _check(child)

    _check(tree.root)
    return count


def _segment_in_rect_pixels(
    s: tuple[int, int],
    t: tuple[int, int],
    rect: Geometry,
) -> int:
    """Length (in pixels) of segment portion inside rect.

    Uses Liang-Barsky clipping to compute the entry/exit parameters t0, t1
    along the segment, then returns the integer Euclidean length of the
    clipped piece. Returns 0 if the segment doesn't intersect the rect.

    Replaces a prior bbox approximation (``dx * dy`` of clipped bounds) that
    overcharged diagonals through wide rects: a diagonal through a 2476x24
    title band reported ~48000 px2 when the actual line-pixels-in-rect
    is ~30 px. The bbox overcharging caused container_label_overlap to
    dominate 84-98% of total score.
    """
    sx, sy = s
    tx, ty = t
    dx = tx - sx
    dy = ty - sy

    x_min, y_min = rect.x, rect.y
    x_max, y_max = rect.x + rect.width, rect.y + rect.height

    # Liang-Barsky parameters
    p = (-dx, dx, -dy, dy)
    q = (sx - x_min, x_max - sx, sy - y_min, y_max - sy)

    t0, t1 = 0.0, 1.0
    for pi, qi in zip(p, q, strict=True):
        if pi == 0:
            if qi < 0:
                return 0  # parallel and outside
            continue
        ti = qi / pi
        if pi < 0:
            if ti > t1:
                return 0
            t0 = max(t0, ti)
        else:
            if ti < t0:
                return 0
            t1 = min(t1, ti)

    if t1 < t0:
        return 0

    # Length of clipped segment
    clipped_dx = (t1 - t0) * dx
    clipped_dy = (t1 - t0) * dy
    length = int(round((clipped_dx**2 + clipped_dy**2) ** 0.5))

    # Pure horizontal/vertical OR colinear segments: ensure >= 1 px (treat line as 1px thick)
    return max(1, length) if t1 > t0 else 0
