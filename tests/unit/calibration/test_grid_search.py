"""GridSearchCalibrator: full-factorial enumeration."""

from __future__ import annotations

import random

import pytest

from zabbix_automap.calibration.contracts import (
    CalibrationCandidate,
    WeightSearchSpace,
)
from zabbix_automap.calibration.grid_search import GridSearchCalibrator
from zabbix_automap.contracts.scoring import ScoreWeights


def _objective_proportional_to_crossings(weights: ScoreWeights) -> CalibrationCandidate:
    return CalibrationCandidate(
        weights=weights,
        objective_value=weights.crossings,
        per_fixture=(),
    )


def test_grid_full_factorial_3_levels_11_axes() -> None:
    """Default 3 levels × 11 axes = 3^11 = 177147 evaluations."""
    cal = GridSearchCalibrator(levels_per_axis=3)
    result = cal.search(
        space=WeightSearchSpace(),
        budget=180000,  # > grid size
        objective_fn=_objective_proportional_to_crossings,
        top_k=5,
    )
    assert result.iteration_count == 3**11
    assert result.strategy == "grid"


def test_grid_2_levels_endpoints_only() -> None:
    """2 levels per axis = endpoints only."""
    cal = GridSearchCalibrator(levels_per_axis=2)
    result = cal.search(
        space=WeightSearchSpace(crossings=(50.0, 1000.0)),
        budget=25000,
        objective_fn=_objective_proportional_to_crossings,
        top_k=2048,
    )
    assert result.iteration_count == 2**11
    crossings_values = {c.weights.crossings for c in result.top_candidates}
    assert crossings_values == {50.0, 1000.0}


def test_grid_budget_below_size_raises() -> None:
    cal = GridSearchCalibrator(levels_per_axis=3)
    with pytest.raises(ValueError, match="budget=100 below grid size"):
        cal.search(
            space=WeightSearchSpace(),
            budget=100,
            objective_fn=_objective_proportional_to_crossings,
        )


def test_grid_budget_threshold_is_n_to_11() -> None:
    """Minimum viable budget is exactly levels^11."""
    cal = GridSearchCalibrator(levels_per_axis=2)
    # 2^11 = 2048; budget of 2047 must raise, 2048 must pass
    with pytest.raises(ValueError, match="budget=2047 below grid size"):
        cal.search(
            space=WeightSearchSpace(),
            budget=2047,
            objective_fn=_objective_proportional_to_crossings,
        )


def test_grid_top_k_sorted() -> None:
    cal = GridSearchCalibrator(levels_per_axis=2)
    result = cal.search(
        space=WeightSearchSpace(),
        budget=10000,
        objective_fn=_objective_proportional_to_crossings,
        top_k=4,
    )
    values = [c.objective_value for c in result.top_candidates]
    assert values == sorted(values)


def test_grid_ignores_rng() -> None:
    """GridSearch is deterministic; rng is accepted but unused."""
    cal = GridSearchCalibrator(levels_per_axis=2)
    result_a = cal.search(
        space=WeightSearchSpace(),
        budget=10000,
        objective_fn=_objective_proportional_to_crossings,
        rng=random.Random(1),
    )
    result_b = cal.search(
        space=WeightSearchSpace(),
        budget=10000,
        objective_fn=_objective_proportional_to_crossings,
        rng=random.Random(99),
    )
    a_values = [c.objective_value for c in result_a.top_candidates]
    b_values = [c.objective_value for c in result_b.top_candidates]
    assert a_values == b_values
