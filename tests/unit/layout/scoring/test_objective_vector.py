"""Property: GeometryScorer's ObjectiveVector.total() equals its scalar score.

This is the math-identity contract — it must hold for every layout the
search loop ever produces, including over_hard_cap candidates (where
both equal math.inf by canvas_fit construction).
"""

from __future__ import annotations

import math

import pytest

from zabbix_automap.contracts import LabelBox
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
    polylines: tuple[tuple[tuple[int, int], ...], ...] = (),
    labels: tuple[LabelBox, ...] = (),
    containers: tuple[Geometry, ...] = (),
) -> ScoringGeometry:
    return ScoringGeometry(
        icon_rects=(),
        label_rects=labels,
        polylines=polylines,
        canvas_width=canvas_w,
        canvas_height=canvas_h,
        container_rects=containers,
    )


def test_score_equals_objectives_total_zero_layout() -> None:
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=CanvasTarget())
    sg = _sg()
    score, _metrics, objectives = scorer.score(sg)
    assert objectives.total() == pytest.approx(score)


def test_score_equals_objectives_total_with_crossings() -> None:
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=CanvasTarget())
    sg = _sg(
        polylines=(
            ((0, 0), (100, 100)),
            ((100, 0), (0, 100)),
        ),
    )
    score, _metrics, objectives = scorer.score(sg)
    assert objectives.total() == pytest.approx(score)
    assert objectives.link_clarity > 0  # crossing contributes here


def test_score_equals_objectives_total_over_hard_cap() -> None:
    """Over-hard-cap returns score=inf; objectives.canvas_fit must be inf so total()=inf."""
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=CanvasTarget())
    # 5x larger than target → growth=5, hard_cap=0.6 → over_cap True
    sg = _sg(canvas_w=4800, canvas_h=2700)
    score, metrics, objectives = scorer.score(sg)
    assert metrics.over_hard_cap is True
    assert score == math.inf
    assert objectives.canvas_fit == math.inf
    assert objectives.total() == math.inf


def test_objective_decomposition_isolates_axes() -> None:
    """Each axis carries only its declared metrics × weights."""
    weights = ScoreWeights()
    scorer = GeometryScorer(weights=weights, canvas=CanvasTarget())
    # Single transversal crossing → only link_clarity is non-zero.
    sg = _sg(polylines=(((0, 0), (100, 100)), ((100, 0), (0, 100))))
    _score, metrics, objectives = scorer.score(sg)
    expected_link = (
        weights.crossings * metrics.crossings + weights.edge_overlap * metrics.edge_overlap_px
    )
    assert objectives.link_clarity == pytest.approx(expected_link)
    assert objectives.label_clarity == 0.0
    assert objectives.container_respect == 0.0


def test_objective_decomposition_canvas_fit_axis() -> None:
    weights = ScoreWeights()
    canvas = CanvasTarget(width=1920, height=1080)
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    # Slightly stretched canvas: 1.0 × ratio, slight aspect deviation, 1.2× area
    sg = _sg(canvas_w=2304, canvas_h=1080)  # ratio ~2.13 vs target 1.78
    _score, metrics, objectives = scorer.score(sg)
    growth_over_budget = max(0.0, metrics.canvas_growth_ratio - 1.0 - weights.canvas_growth_budget)
    expected_canvas = (
        weights.aspect_penalty * metrics.aspect_deviation
        + weights.canvas_growth * growth_over_budget
    )
    assert objectives.canvas_fit == pytest.approx(expected_canvas)


def test_score_equals_objectives_total_with_cluster_aspect() -> None:
    """Math identity holds when cluster_aspect_deviation_sum is non-zero."""
    weights = ScoreWeights(cluster_aspect_penalty=100.0)
    canvas = CanvasTarget(width=1920, height=1080, aspect_tolerance=0.0)
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    stretched = Geometry(x=0, y=0, width=1000, height=100)
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=1920,
        canvas_height=1080,
        container_rects=(),
        aspect_qualifying_container_rects=(stretched,),
    )
    score, _metrics, objectives = scorer.score(sg)
    assert objectives.total() == pytest.approx(score)
