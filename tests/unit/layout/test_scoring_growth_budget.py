from __future__ import annotations

import math

from zabbix_automap.contracts.scoring import ScoreWeights


def _canvas_growth_contribution(growth_ratio: float, weights: ScoreWeights) -> float:
    """Local re-implementation of the canvas_growth contribution rule.

    Pins the contract documented on ScoreWeights.canvas_growth_budget.
    If layout/scoring.py drifts, the docstring there must be updated.
    """
    overage = max(0.0, growth_ratio - 1.0 - weights.canvas_growth_budget)
    return weights.canvas_growth * overage


def test_within_budget_contributes_zero() -> None:
    """At the exact budget edge (ratio == 1.0 + budget), contribution must be 0."""
    weights = ScoreWeights()
    growth_ratio = 1.0 + weights.canvas_growth_budget  # exactly at edge
    assert math.isclose(_canvas_growth_contribution(growth_ratio, weights), 0.0, abs_tol=1e-9)


def test_exceeding_budget_scales_linearly_with_overage() -> None:
    """0.20 over the default 0.30 budget → contribution == canvas_growth * 0.20."""
    weights = ScoreWeights()
    growth_ratio = 1.50  # 1.0 + 0.30 budget + 0.20 overage
    expected = weights.canvas_growth * 0.20  # default: 1000 * 0.20 = 200.0
    assert math.isclose(_canvas_growth_contribution(growth_ratio, weights), expected)


def test_below_target_contributes_zero() -> None:
    """Canvas smaller than target (ratio < 1.0) must contribute 0."""
    weights = ScoreWeights()
    growth_ratio = 0.85
    assert _canvas_growth_contribution(growth_ratio, weights) == 0.0
