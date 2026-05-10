"""F-16 — co-linear edge overlap detection.

The legacy ``crossings`` metric uses a strict transversal-intersection
test, so two parallel segments that lie on top of each other (one inside
another) score zero — visually worse than a single X-crossing yet
invisible to the scorer. This test pins the new ``edge_overlap_px``
metric and the ``ScoreWeights.edge_overlap`` weight that punishes such
overlap, motivating the iterative search to spread links across distinct
corridors / introduce more waypoints.
"""

from __future__ import annotations

from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    ScoreWeights,
    ScoringGeometry,
)
from zabbix_automap.layout.scoring import GeometryScorer


def _sg(polys: tuple[tuple[tuple[int, int], ...], ...]) -> ScoringGeometry:
    return ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=polys,
        canvas_width=1000,
        canvas_height=1000,
    )


def _scorer(weights: ScoreWeights | None = None) -> GeometryScorer:
    canvas = CanvasTarget(width=1000, height=1000, aspect_tolerance=10.0)
    return GeometryScorer(weights=weights or ScoreWeights(), canvas=canvas)


def test_x_crossing_does_not_count_as_edge_overlap() -> None:
    """Pure X-pattern (single intersection point) registers a crossing,
    but contributes ZERO to ``edge_overlap_px``. F-16 explicitly excludes
    the X case — only co-linear sharing matters."""
    polys = (((0, 0), (100, 100)), ((0, 100), (100, 0)))
    _, metrics, _ = _scorer().score(_sg(polys))
    assert metrics.crossings == 1
    assert metrics.edge_overlap_px == 0


def test_collinear_overlap_detected() -> None:
    """Two horizontal segments at the same y, second fully inside first.
    Expect 60 px of overlap (segment B spans x=20..80, length 60)."""
    polys = (((0, 0), (100, 0)), ((20, 0), (80, 0)))
    _, metrics, _ = _scorer().score(_sg(polys))
    # Crossings: zero — they don't transversally cross.
    assert metrics.crossings == 0
    # Overlap: 60 px (full length of segment B inside segment A).
    assert metrics.edge_overlap_px == 60


def test_collinear_overlap_partial() -> None:
    """Half-overlap: A spans 0..100, B spans 50..150 → 50 px shared."""
    polys = (((0, 50), (100, 50)), ((50, 50), (150, 50)))
    _, metrics, _ = _scorer().score(_sg(polys))
    assert metrics.edge_overlap_px == 50


def test_parallel_far_apart_no_overlap() -> None:
    """Two horizontal segments separated by more than ``dist_tol_px``
    (default 4 px) → not co-linear, zero overlap."""
    polys = (((0, 0), (100, 0)), ((0, 100), (100, 100)))
    _, metrics, _ = _scorer().score(_sg(polys))
    assert metrics.edge_overlap_px == 0


def test_parallel_within_tolerance_counts_as_overlap() -> None:
    """Two horizontal segments separated by 2 px — within the default
    ``dist_tol_px=4`` → still co-linear, full overlap counts."""
    polys = (((0, 0), (100, 0)), ((10, 2), (90, 2)))
    _, metrics, _ = _scorer().score(_sg(polys))
    assert metrics.edge_overlap_px == 80  # B spans 10..90, fully inside A


def test_perpendicular_segments_no_overlap() -> None:
    """One horizontal, one vertical, sharing midpoint → not parallel."""
    polys = (((0, 50), (100, 50)), ((50, 0), (50, 100)))
    _, metrics, _ = _scorer().score(_sg(polys))
    # They cross at (50, 50) → counts as a crossing
    assert metrics.crossings == 1
    # But not co-linear
    assert metrics.edge_overlap_px == 0


def test_same_polyline_segments_skipped() -> None:
    """Adjacent segments of the same polyline can be co-linear (a
    multi-cell A* run) but must not count against themselves."""
    polys = (((0, 0), (50, 0), (100, 0)),)  # single polyline, two segments
    _, metrics, _ = _scorer().score(_sg(polys))
    assert metrics.edge_overlap_px == 0


def test_edge_overlap_contributes_to_score() -> None:
    """``edge_overlap`` weight scales the metric into the aggregate score.

    Weight = 50.0, overlap = 60 px → 3000 score addition. This is the
    F-16 hammer that makes co-linear overlap cost more than a single
    crossing when the overlap length exceeds ``crossings/edge_overlap``
    (= 20 px at default weights)."""
    polys = (((0, 0), (100, 0)), ((20, 0), (80, 0)))
    weights = ScoreWeights(
        crossings=0.0,
        host_label_overlap=0.0,
        link_label_overlap=0.0,
        aspect_penalty=0.0,
        canvas_growth=0.0,
        edge_overlap=50.0,
    )
    score, metrics, _ = _scorer(weights).score(_sg(polys))
    assert metrics.edge_overlap_px == 60
    assert score == 3000.0


def test_default_weights_punish_overlap_more_than_single_crossing() -> None:
    """Default ``edge_overlap`` weight + 60 px overlap should outweigh a
    single transversal crossing. Concretely encodes the user's intent:
    "co-linear sharing is worse than X-crossing"."""
    overlap_polys = (((0, 0), (100, 0)), ((20, 0), (80, 0)))  # 60 px overlap
    cross_polys = (((0, 0), (100, 100)), ((0, 100), (100, 0)))  # 1 crossing

    overlap_score, _, _ = _scorer().score(_sg(overlap_polys))
    cross_score, _, _ = _scorer().score(_sg(cross_polys))
    assert overlap_score > cross_score, (
        f"co-linear overlap should be punished harder than a single X "
        f"crossing under default weights; got overlap={overlap_score} "
        f"cross={cross_score}"
    )
