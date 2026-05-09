"""GeometryScorer: crossings and aggregate score."""

from __future__ import annotations

import math

import pytest

from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    ScoreWeights,
    ScoringGeometry,
)
from zabbix_automap.layout.scoring import GeometryScorer


def _empty_baseline() -> ScoringGeometry:
    return ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=1000,
        canvas_height=1000,
    )


def test_zero_crossings_zero_score() -> None:
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(((0, 0), (10, 10)), ((20, 0), (30, 10))),
        canvas_width=1000,
        canvas_height=1000,
    )
    canvas = CanvasTarget(width=1000, height=1000, aspect_tolerance=0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    score, metrics = scorer.score(sg, baseline=_empty_baseline())
    assert metrics.crossings == 0
    assert score == 0.0


def test_one_crossing_adds_w_crossings() -> None:
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(((0, 0), (100, 100)), ((0, 100), (100, 0))),  # X
        canvas_width=1000,
        canvas_height=1000,
    )
    canvas = CanvasTarget(width=1000, height=1000, aspect_tolerance=0.3)
    weights = ScoreWeights(crossings=1000.0)
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, metrics = scorer.score(sg, baseline=_empty_baseline())
    assert metrics.crossings == 1
    assert score == 1000.0


def test_canvas_growth_under_budget_no_penalty() -> None:
    """Up to +30% canvas growth from baseline is unpenalised."""
    canvas = CanvasTarget(width=1920, height=1080, aspect_tolerance=0.3)
    weights = ScoreWeights(
        crossings=0.0,
        label_overlap=0.0,
        aspect_penalty=0.0,
        canvas_growth=5000.0,
        canvas_growth_budget=0.30,
        canvas_hard_cap=0.60,
    )
    baseline = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=1000,
        canvas_height=1000,
    )
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=1140,
        canvas_height=1000,  # +14% growth
    )
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, _ = scorer.score(sg, baseline=baseline)
    assert score == 0.0


def test_canvas_growth_over_budget_penalised() -> None:
    """Growth above 30% (and below 60% hard cap) is penalised linearly."""
    canvas = CanvasTarget(width=1920, height=1080, aspect_tolerance=10.0)
    weights = ScoreWeights(
        crossings=0.0,
        label_overlap=0.0,
        aspect_penalty=0.0,
        canvas_growth=5000.0,
        canvas_growth_budget=0.30,
        canvas_hard_cap=0.60,
    )
    baseline = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=1000,
        canvas_height=1000,
    )
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=1500,
        canvas_height=1000,  # +50% growth, 0.20 over budget
    )
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, _ = scorer.score(sg, baseline=baseline)
    assert score == pytest.approx(0.20 * 5000.0, abs=10.0)


def test_canvas_growth_above_hard_cap_returns_inf() -> None:
    """Growth above 60% is rejected outright (score == inf)."""
    canvas = CanvasTarget(width=1920, height=1080, aspect_tolerance=10.0)
    weights = ScoreWeights(canvas_hard_cap=0.60)
    baseline = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=1000,
        canvas_height=1000,
    )
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=1700,
        canvas_height=1000,  # +70% growth
    )
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, metrics = scorer.score(sg, baseline=baseline)
    assert score == math.inf
    assert metrics.over_hard_cap is True
