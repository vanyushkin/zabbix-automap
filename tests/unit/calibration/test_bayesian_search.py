"""BayesianSearchCalibrator (skopt-backed)."""

from __future__ import annotations

import random

from zabbix_automap.calibration.bayesian_search import BayesianSearchCalibrator
from zabbix_automap.calibration.contracts import (
    CalibrationCandidate,
    WeightSearchSpace,
)
from zabbix_automap.contracts.scoring import ScoreWeights


def _objective_proportional_to_crossings(weights: ScoreWeights) -> CalibrationCandidate:
    return CalibrationCandidate(
        weights=weights,
        objective_value=weights.crossings,
        per_fixture=(),
    )


def test_bayesian_honors_budget() -> None:
    cal = BayesianSearchCalibrator()
    result = cal.search(
        space=WeightSearchSpace(),
        budget=8,
        objective_fn=_objective_proportional_to_crossings,
        top_k=3,
        rng=random.Random(42),
    )
    assert result.iteration_count == 8
    assert result.strategy == "bayesian"


def test_bayesian_top_k_sorted_ascending() -> None:
    cal = BayesianSearchCalibrator()
    result = cal.search(
        space=WeightSearchSpace(),
        budget=12,
        objective_fn=_objective_proportional_to_crossings,
        top_k=5,
        rng=random.Random(42),
    )
    values = [c.objective_value for c in result.top_candidates]
    assert values == sorted(values)


def test_bayesian_deterministic_with_seed() -> None:
    cal = BayesianSearchCalibrator()
    result_a = cal.search(
        space=WeightSearchSpace(),
        budget=8,
        objective_fn=_objective_proportional_to_crossings,
        top_k=3,
        rng=random.Random(42),
    )
    result_b = cal.search(
        space=WeightSearchSpace(),
        budget=8,
        objective_fn=_objective_proportional_to_crossings,
        top_k=3,
        rng=random.Random(42),
    )
    a_values = [c.objective_value for c in result_a.top_candidates]
    b_values = [c.objective_value for c in result_b.top_candidates]
    assert a_values == b_values


def test_bayesian_minimum_budget_4_for_skopt_init() -> None:
    """skopt requires >= n_initial_points samples to fit GP. We default to 4."""
    cal = BayesianSearchCalibrator()
    # budget=4 should work (matches default n_initial_points)
    result = cal.search(
        space=WeightSearchSpace(),
        budget=4,
        objective_fn=_objective_proportional_to_crossings,
        top_k=2,
        rng=random.Random(0),
    )
    assert result.iteration_count == 4


def test_bayesian_samples_within_bounds() -> None:
    cal = BayesianSearchCalibrator()
    space = WeightSearchSpace(crossings=(100.0, 200.0))
    result = cal.search(
        space=space,
        budget=10,
        objective_fn=_objective_proportional_to_crossings,
        top_k=10,
        rng=random.Random(42),
    )
    for cand in result.top_candidates:
        assert 100.0 <= cand.weights.crossings <= 200.0
