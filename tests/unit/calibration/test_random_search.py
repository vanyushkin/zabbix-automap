"""RandomSearchCalibrator: uniform sampling of WeightSearchSpace."""

from __future__ import annotations

import math
import random

from zabbix_automap.calibration.contracts import (
    CalibrationCandidate,
    WeightSearchSpace,
)
from zabbix_automap.calibration.random_search import RandomSearchCalibrator
from zabbix_automap.contracts.scoring import ScoreWeights


def _objective_proportional_to_crossings(weights: ScoreWeights) -> CalibrationCandidate:
    """Synthetic objective: minimise weights.crossings (lower-is-better)."""
    return CalibrationCandidate(
        weights=weights,
        objective_value=weights.crossings,
        per_fixture=(),
    )


def test_random_search_honors_budget_exactly() -> None:
    cal = RandomSearchCalibrator()
    result = cal.search(
        space=WeightSearchSpace(),
        budget=10,
        objective_fn=_objective_proportional_to_crossings,
        top_k=3,
        rng=random.Random(42),
    )
    assert result.iteration_count == 10
    assert result.strategy == "random"


def test_random_search_top_k_sorted_ascending() -> None:
    cal = RandomSearchCalibrator()
    result = cal.search(
        space=WeightSearchSpace(),
        budget=20,
        objective_fn=_objective_proportional_to_crossings,
        top_k=5,
        rng=random.Random(42),
    )
    assert len(result.top_candidates) == 5
    values = [c.objective_value for c in result.top_candidates]
    assert values == sorted(values)


def test_random_search_top_k_clamped_to_budget() -> None:
    cal = RandomSearchCalibrator()
    result = cal.search(
        space=WeightSearchSpace(),
        budget=3,
        objective_fn=_objective_proportional_to_crossings,
        top_k=10,
        rng=random.Random(42),
    )
    assert len(result.top_candidates) == 3


def test_random_search_deterministic_with_seed() -> None:
    cal = RandomSearchCalibrator()
    result_a = cal.search(
        space=WeightSearchSpace(),
        budget=5,
        objective_fn=_objective_proportional_to_crossings,
        top_k=3,
        rng=random.Random(42),
    )
    result_b = cal.search(
        space=WeightSearchSpace(),
        budget=5,
        objective_fn=_objective_proportional_to_crossings,
        top_k=3,
        rng=random.Random(42),
    )
    a_values = [c.objective_value for c in result_a.top_candidates]
    b_values = [c.objective_value for c in result_b.top_candidates]
    assert a_values == b_values


def test_random_search_samples_within_bounds() -> None:
    cal = RandomSearchCalibrator()
    space = WeightSearchSpace(crossings=(100.0, 200.0))
    result = cal.search(
        space=space,
        budget=20,
        objective_fn=_objective_proportional_to_crossings,
        top_k=20,
        rng=random.Random(42),
    )
    for cand in result.top_candidates:
        assert 100.0 <= cand.weights.crossings <= 200.0


def test_random_search_log_scale_for_wide_ranges() -> None:
    """Range > 100x should use log-uniform sampling.

    With log scale, the median sample of (1, 10000) ≈ 100 (geometric mid).
    With linear scale, the median ≈ 5000 (arithmetic mid). 100 evaluations is
    enough to distinguish these reliably (the test just checks the median
    is closer to geometric mid than arithmetic mid).
    """
    cal = RandomSearchCalibrator()
    space = WeightSearchSpace(crossings=(1.0, 10000.0))
    result = cal.search(
        space=space,
        budget=100,
        objective_fn=_objective_proportional_to_crossings,
        top_k=100,
        rng=random.Random(42),
    )
    samples = [c.weights.crossings for c in result.top_candidates]
    median = sorted(samples)[len(samples) // 2]
    geometric_mid = math.sqrt(1.0 * 10000.0)  # ~ 100
    arithmetic_mid = (1.0 + 10000.0) / 2  # ~ 5000.5
    # Median should be much closer to geometric (100) than arithmetic (5000)
    assert abs(median - geometric_mid) < abs(median - arithmetic_mid)
