"""Cluster-aware aspect penalty: per-container deviation summed into canvas_fit."""

from __future__ import annotations

import pytest

from zabbix_automap.contracts.layout import Geometry
from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    ScoreWeights,
    ScoringGeometry,
)
from zabbix_automap.layout.scoring import GeometryScorer


def _sg(
    *,
    canvas_w: int = 1920,
    canvas_h: int = 1080,
    qualifying_containers: tuple[Geometry, ...] = (),
) -> ScoringGeometry:
    return ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=canvas_w,
        canvas_height=canvas_h,
        container_rects=(),
        aspect_qualifying_container_rects=qualifying_containers,
    )


def test_cluster_aspect_zero_when_no_qualifying_containers() -> None:
    weights = ScoreWeights(cluster_aspect_penalty=100.0)
    scorer = GeometryScorer(weights=weights, canvas=CanvasTarget())
    sg = _sg()
    _score, metrics, _objectives = scorer.score(sg)
    assert metrics.cluster_aspect_deviation_sum == 0.0


def test_cluster_aspect_zero_for_well_proportioned_container() -> None:
    """Container at canvas-target aspect contributes 0 deviation."""
    weights = ScoreWeights(cluster_aspect_penalty=100.0)
    canvas = CanvasTarget(width=1920, height=1080)  # aspect 1.78
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    well_shaped = Geometry(x=0, y=0, width=192, height=108)
    sg = _sg(qualifying_containers=(well_shaped,))
    _score, metrics, _objectives = scorer.score(sg)
    assert metrics.cluster_aspect_deviation_sum == 0.0


def test_cluster_aspect_penalty_for_stretched_container() -> None:
    """A 10:1 strip in a 16:9 canvas contributes a large deviation."""
    weights = ScoreWeights(cluster_aspect_penalty=100.0)
    canvas = CanvasTarget(width=1920, height=1080, aspect_tolerance=0.3)
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    stretched = Geometry(x=0, y=0, width=1000, height=100)  # aspect 10
    sg = _sg(qualifying_containers=(stretched,))
    _score, metrics, _objectives = scorer.score(sg)
    # |10 - 1.78| - 0.3 = 7.92
    assert metrics.cluster_aspect_deviation_sum == pytest.approx(7.92, abs=0.01)


def test_cluster_aspect_sum_across_containers() -> None:
    """Multiple stretched containers sum their deviations."""
    weights = ScoreWeights(cluster_aspect_penalty=100.0)
    canvas = CanvasTarget(width=1920, height=1080, aspect_tolerance=0.0)
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    a = Geometry(x=0, y=0, width=1000, height=100)  # aspect 10
    b = Geometry(x=0, y=0, width=200, height=100)  # aspect 2
    sg = _sg(qualifying_containers=(a, b))
    _score, metrics, _objectives = scorer.score(sg)
    # |10 - 1.78| + |2 - 1.78| = 8.22 + 0.22 = 8.44
    assert metrics.cluster_aspect_deviation_sum == pytest.approx(8.44, abs=0.01)


def test_cluster_aspect_term_in_canvas_fit_axis() -> None:
    """The new term appears in objectives.canvas_fit; identity preserved."""
    weights = ScoreWeights(cluster_aspect_penalty=100.0)
    canvas = CanvasTarget(width=1920, height=1080, aspect_tolerance=0.0)
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    stretched = Geometry(x=0, y=0, width=1000, height=100)
    sg = _sg(qualifying_containers=(stretched,))
    score, metrics, objectives = scorer.score(sg)
    expected_cluster_term = weights.cluster_aspect_penalty * metrics.cluster_aspect_deviation_sum
    # canvas_fit must INCLUDE the cluster term (plus possibly aspect/growth contributions).
    assert objectives.canvas_fit >= expected_cluster_term
    # Math identity preserved
    assert objectives.total() == pytest.approx(score)


def test_cluster_aspect_zero_height_container_skipped() -> None:
    """Defensive: a degenerate zero-height container does not divide-by-zero."""
    weights = ScoreWeights(cluster_aspect_penalty=100.0)
    canvas = CanvasTarget()
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    degenerate = Geometry(x=0, y=0, width=100, height=0)
    sg = _sg(qualifying_containers=(degenerate,))
    _score, metrics, _objectives = scorer.score(sg)
    assert metrics.cluster_aspect_deviation_sum >= 0.0
