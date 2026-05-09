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
    score, metrics = scorer.score(sg)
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
    score, metrics = scorer.score(sg)
    assert metrics.crossings == 1
    assert score == 1000.0


def test_canvas_growth_under_budget_no_penalty() -> None:
    """Up to the configured budget of growth above the *target* canvas
    area is unpenalised (F-10: target-anchored, not first-iteration)."""
    canvas = CanvasTarget(width=1000, height=1000, aspect_tolerance=0.3)
    weights = ScoreWeights(
        crossings=0.0,
        label_overlap=0.0,
        aspect_penalty=0.0,
        canvas_growth=5000.0,
        canvas_growth_budget=0.30,
        canvas_hard_cap=0.60,
    )
    # target_area = 1_000_000; sg.area = 1_140_000 → growth = 1.14
    # → growth_over_budget = max(0, 1.14 - 1 - 0.30) = 0 → no penalty.
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=1140,
        canvas_height=1000,
    )
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, _ = scorer.score(sg)
    assert score == 0.0


def test_canvas_growth_over_budget_penalised() -> None:
    """Growth above the budget (and below the hard cap) is penalised
    linearly against the target canvas area."""
    canvas = CanvasTarget(width=1000, height=1000, aspect_tolerance=10.0)
    weights = ScoreWeights(
        crossings=0.0,
        label_overlap=0.0,
        aspect_penalty=0.0,
        canvas_growth=5000.0,
        canvas_growth_budget=0.30,
        canvas_hard_cap=0.60,
    )
    # target_area = 1_000_000; sg.area = 1_500_000 → growth = 1.50
    # → growth_over_budget = 1.50 - 1 - 0.30 = 0.20.
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=1500,
        canvas_height=1000,
    )
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, _ = scorer.score(sg)
    assert score == pytest.approx(0.20 * 5000.0, abs=10.0)


def test_canvas_growth_above_hard_cap_returns_inf() -> None:
    """Growth above the hard cap is rejected outright (score == inf).

    With ``canvas_hard_cap=0.50`` (current default), a candidate canvas
    that exceeds the target area by more than 50% is discarded.
    """
    canvas = CanvasTarget(width=1000, height=1000, aspect_tolerance=10.0)
    weights = ScoreWeights(canvas_hard_cap=0.50)
    # target_area = 1_000_000; sg.area = 2_000_000 → growth = 2.00 → past cap.
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=2000,
        canvas_height=1000,
    )
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, metrics = scorer.score(sg)
    assert score == math.inf
    assert metrics.over_hard_cap is True
