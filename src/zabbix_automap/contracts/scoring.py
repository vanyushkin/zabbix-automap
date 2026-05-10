"""Contracts shared by GeometryScorer + ScoringGeometryBuilder + LayoutSearchStrategy."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from zabbix_automap.contracts.layout import Geometry


@dataclass(frozen=True)
class CanvasTarget:
    """User-facing canvas target. `aspect_ratio` is derived, never stored."""

    width: int = 1920
    height: int = 1080
    aspect_tolerance: float = 0.3

    @property
    def aspect_ratio(self) -> float:
        """Width / height ratio of the canvas target."""
        return self.width / self.height


@dataclass(frozen=True)
class LabelBox:
    """A labeled rectangle (host/container/link/waypoint) for label-overlap scoring."""

    rect: Geometry
    kind: Literal["host_label", "container_label", "link_label", "waypoint_metric"]
    owner_id: str


@dataclass(frozen=True)
class ScoringGeometry:
    """Materialised geometry used by GeometryScorer.

    `canvas_width` / `canvas_height` are the LayoutResult.canvas dimensions
    (post-routing). `polylines` are the routed link paths in absolute
    coordinates. ``container_rects`` (F-19) are the full rectangles of
    every non-root container — used to penalise links that cross
    unrelated containers' borders or pass through their title bands.
    """

    icon_rects: tuple[Geometry, ...]
    label_rects: tuple[LabelBox, ...]
    polylines: tuple[tuple[tuple[int, int], ...], ...]
    canvas_width: int
    canvas_height: int
    container_rects: tuple[Geometry, ...] = ()
    aspect_qualifying_container_rects: tuple[
        Geometry, ...
    ] = ()  # NEW: T6 (subset of container_rects with >= 2 children)
    # C2: per-parent (geometry, children-geometries) pairs for fill-deviation scoring.
    # Only containers with ≥2 direct children are included (same filter as
    # aspect_qualifying_container_rects).
    parent_children_rects: tuple[tuple[Geometry, tuple[Geometry, ...]], ...] = ()
    # G5: layout scale from LayoutResult.scale — carried through ScoringGeometry so
    # GeometryScorer.score() can compute the scale_below_floor metric without needing
    # a direct LayoutResult reference.
    layout_scale: float = 1.0

    @property
    def area(self) -> int:
        """Total canvas area in px^2."""
        return self.canvas_width * self.canvas_height

    @property
    def aspect(self) -> float:
        """Canvas width / height ratio (0.0 when height is zero)."""
        return self.canvas_width / self.canvas_height if self.canvas_height else 0.0


@dataclass(frozen=True)
class ScoreWeights:
    """Per-term weights of the layout-search objective function."""

    # F-16 rebalance — user feedback: "пересечение полезное, просто
    # важность опустим пониже". Transversal X-crossings remain a useful
    # signal (a tiebreaker between otherwise-equivalent layouts) but
    # they are no longer the dominant penalty term. ``edge_overlap``
    # below carries the real visual cost: when two links lie on top of
    # each other the viewer cannot tell them apart, which is strictly
    # worse than letting them cross at a point.
    #
    # Calibration target: at default weights, 4 px of co-linear sharing
    # equals one X-crossing (200 = 50 × 4). Anything beyond a 4 px cell
    # of overlap costs more than letting the lines cross — the
    # iterative search naturally trades a few crossings for clean
    # corridor separation.
    # Phase E recalibration: aspect-aware objective pushed aspect_penalty to max
    # and lowered parent_fill_penalty from 100 to 10 (removes tall-stack reward).
    # Phase E.2: bumped aspect_penalty to 120000 after live-pipeline analysis showed
    # the 1-column layout saved ~105k in label/crossing penalties vs 2-column; the
    # aspect difference (1.22 vs 0.20) needs >103k penalty to override → 120k adds
    # enough margin so wide-grid wins even on worst-case fixture label density.
    # Phase E.3: raised to 220000 after full-topology analysis of visual_topology_default
    # showed the production fixture's 4-city topology saves ~223k in label/crossing
    # penalties in a 1-column (portrait) layout vs 2-column (wide) — the actual
    # penalty gap is 2× larger than the E.2 estimate. The flip threshold is ~213k;
    # 220k adds a ~7k margin to ensure wide-grid wins on this fixture.
    crossings: float = 50.0
    host_label_overlap: float = 0.5  # WAS: label_overlap
    link_label_overlap: float = 20.0  # NEW: link labels are denser / more critical
    aspect_penalty: float = 220000.0
    canvas_growth: float = 1000.0
    # ``canvas_growth_budget`` defines how far a candidate canvas may exceed
    # the *target* before the ``canvas_growth`` penalty starts. The metric
    # ``canvas_growth_ratio = candidate_area / target_area`` enters the score
    # via ``canvas_growth * max(0, ratio - 1.0 - canvas_growth_budget)``.
    #
    # Worked example with defaults (canvas_growth=1000, budget=0.30, target=1920×1080):
    #   ratio = 1.30 (candidate area ≈ 2.66 Mpx)  → contribution = 0   (free)
    #   ratio = 1.50 (candidate area ≈ 3.11 Mpx)  → contribution = 200
    #   ratio = 1.80 (candidate area ≈ 3.73 Mpx)  → contribution = 500
    #
    # ``canvas_hard_cap`` (below) is the *absolute* ceiling; once
    # ``ratio - 1.0 > canvas_hard_cap`` the scorer returns +inf and the
    # candidate is rejected outright by the search loop.
    canvas_growth_budget: float = 0.30
    canvas_hard_cap: float = 0.60
    # F-16: per-pixel cost of co-linear edge overlap (two segments lying
    # on top of each other for some length). Pure transversal crossings
    # are scored separately by ``crossings`` — this dimension catches the
    # "lines running inside one another" case the crossing test misses.
    edge_overlap: float = 156.0
    # F-16: tolerances for the co-linear test. ``angle_tol_deg`` admits
    # near-parallel segments (production routers emit axis-aligned paths
    # but gap_fill emits diagonals — tolerate a few degrees of float
    # drift on the diagonal case). ``dist_tol_px`` tolerates segments
    # offset by a few pixels (default 4 ≈ A* default cell size, so
    # adjacent-cell parallel runs still register as overlap).
    edge_overlap_angle_tol_deg: float = 5.0
    edge_overlap_dist_tol_px: float = 4.0
    # F-19: per-pixel cost of a link crossing a container's title-band
    # rectangle. Container titles are short text rendered in the band at
    # the top of every container; lines crossing the title obscure it.
    # Mirror of ``host_label_overlap`` with kind="container_label" enabled
    # (those labels were previously excluded from the link×label test).
    container_label_overlap: float = 4.3
    # F-19: penalty per link segment that crosses a container's border
    # rectangle (entry or exit side). Segments going from a parent
    # container to one of its own children are exempt — they legitimately
    # need to enter the child container. Counts unrelated containers'
    # borders only, which is the visual noise the user wants to reduce.
    container_border_cross: float = 294.0
    # ``cluster_aspect_penalty`` and ``aspect_penalty`` BOTH live on the
    # ``canvas_fit`` axis but operate at different scopes:
    #   - ``aspect_penalty`` (220000): penalises the *global* canvas aspect
    #     ratio deviating from target.
    #   - ``cluster_aspect_penalty`` (990): penalises *per-container* aspect
    #     ratio deviating from a square-ish ideal (computed in
    #     layout/scoring.py:_cluster_aspect_deviation_sum).
    # The two can pull in opposite directions: making one container fatter
    # to fix its cluster aspect can elongate the global canvas, raising the
    # aspect_penalty term. The empirically-tuned weight ratio (≈ 220:1) is
    # what keeps the global term dominant; if you re-balance one, re-run
    # `scripts/regen-calibration-baseline` and inspect explain output.
    cluster_aspect_penalty: float = 990.0
    # Per-pixel² cost of an icon (host/cloud/gateway) overlapping a label rect
    # (host_label or link_label). Captures the failure mode where a cloud
    # icon sits on top of a neighbour's trigger-row label, which the
    # label×polyline test misses entirely.
    icon_label_overlap: float = 1.0
    # Phase E: lowered from 100 → 10 — removes the parent_fill reward that
    # caused tall-stack pathology (tight vertical packing minimised fill deviation).
    parent_fill_penalty: float = 10.0
    # G2: penalty per px² of child container area extending beyond its direct parent.
    # Default 100 → 100 px² overflow ≈ score 10 000 (conservative; calibration tunes).
    child_overflow_penalty: float = 100.0
    # G2: penalty per host/leaf element placed outside every container in the tree.
    # Default 50 000 ≈ "half a typical link_clarity term" — notable but not catastrophic.
    host_outside_container_penalty: float = 50_000.0
    # G5: applied when layout scale < 0.5 (icons overlap their padding — unreadable).
    # Default 2M makes the penalty dominant-but-not-catastrophic: scale=0.23 → metric=0.27
    # → contribution=540K, roughly 65% of a typical test-client score. Bumping the knob
    # does NOT fix the root cause (canvas too small); doctor surfaces the actionable fix.
    scale_floor_penalty: float = 2_000_000.0


@dataclass(frozen=True)
class Metrics:
    """Per-iteration scoring metrics.

    ``canvas_growth_ratio`` is the candidate canvas area divided by the
    *target* canvas area (``CanvasTarget.width * height``). A value of
    1.0 means the candidate matches the target; >1.0 means it exceeds
    the target (and is penalised once it goes past
    ``ScoreWeights.canvas_growth_budget``).

    ``edge_overlap_px`` (F-16) is the total length, in pixels, of
    co-linear (parallel + close) segments belonging to *different*
    polylines. Visual cost: when two links share a segment, the viewer
    cannot tell which goes where — strictly worse than a transversal
    X crossing.
    """

    crossings: int
    host_label_overlap_px: int  # WAS: label_overlap_px
    link_label_overlap_px: int  # NEW: link labels scored separately
    canvas_aspect: float
    aspect_deviation: float
    canvas_growth_ratio: float
    edge_overlap_px: int = 0
    container_label_overlap_px: int = 0
    container_border_crossings: int = 0
    over_hard_cap: bool = False
    cluster_aspect_deviation_sum: float = 0.0  # NEW: sum of per-container aspect deviations (T6)
    icon_label_overlap_px: int = 0
    # Sum of (1 - children_tight_bbox_area / parent_inner_area) over containers
    # with ≥2 children. Higher = more wasted space inside parent containers.
    parent_fill_deviation_sum: float = 0.0
    # G2: pixel² area by which child container rects extend beyond their direct parent.
    # Zero in healthy layouts; any value > 0 indicates a layout geometry bug.
    child_overflow_parent_area: float = 0.0
    # G2: count of host/leaf elements whose center lies outside every container.
    # Top-level hosts in a container-free tree are exempt (no containment hierarchy
    # to violate). Non-zero signals clouds or waypoints placed past city right-edge.
    host_outside_container_count: int = 0
    # G5: max(0, 0.5 - scale) — positive when the layout scale is below 0.5,
    # meaning icons will overlap their padding and the map is unreadable.
    scale_below_floor: float = 0.0
