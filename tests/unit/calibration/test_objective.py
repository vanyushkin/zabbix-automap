"""CalibrationObjective: per-fixture aggregation → calibration scalar."""

from __future__ import annotations

import math

import pytest

from zabbix_automap.calibration.contracts import FixtureRunSummary
from zabbix_automap.calibration.objective import CalibrationObjective
from zabbix_automap.contracts import ObjectiveVector


def _summary(
    *,
    fixture: str,
    winner_score: float,
    pareto_size: int = 3,
    axis_ranges: tuple[tuple[float, float], ...] | None = None,
    winner_aspect_deviation: float = 0.0,
) -> FixtureRunSummary:
    return FixtureRunSummary(
        fixture=fixture,
        winner_score=winner_score,
        winner_objectives=ObjectiveVector(0.0, 0.0, 0.0, 0.0),
        pareto_size=pareto_size,
        pareto_axis_ranges=axis_ranges or ((0.0, 1.0), (0.0, 1.0), (0.0, 1.0), (0.0, 1.0)),
        winner_aspect_deviation=winner_aspect_deviation,
    )


def test_objective_sums_normalized_scores() -> None:
    obj = CalibrationObjective(baseline={"a": 100.0, "b": 200.0})
    per_fixture = (
        _summary(fixture="a", winner_score=50.0),  # ratio 0.5
        _summary(fixture="b", winner_score=400.0),  # ratio 2.0
    )
    assert obj.evaluate(per_fixture) == pytest.approx(2.5)


def test_objective_pareto_collapse_penalty_triggers_when_all_singletons() -> None:
    obj = CalibrationObjective(baseline={"a": 100.0}, pareto_collapse_penalty=99.0)
    per_fixture = (_summary(fixture="a", winner_score=100.0, pareto_size=1),)
    # baseline 1.0 + penalty 99.0
    assert obj.evaluate(per_fixture) == pytest.approx(100.0)


def test_objective_pareto_collapse_skipped_when_one_fixture_has_front() -> None:
    obj = CalibrationObjective(baseline={"a": 100.0, "b": 100.0}, pareto_collapse_penalty=99.0)
    per_fixture = (
        _summary(fixture="a", winner_score=100.0, pareto_size=1),
        _summary(fixture="b", winner_score=100.0, pareto_size=2),  # not collapsed
    )
    # No penalty because b has front_size > 1
    assert obj.evaluate(per_fixture) == pytest.approx(2.0)


def test_objective_axis_collapse_penalty_triggers_when_axis_zero_variance() -> None:
    obj = CalibrationObjective(baseline={"a": 100.0, "b": 100.0}, axis_collapse_penalty=50.0)
    # Both fixtures have container_respect (axis index 2) range (0, 0): zero variance.
    per_fixture = (
        _summary(
            fixture="a",
            winner_score=100.0,
            axis_ranges=((0.0, 5.0), (0.0, 5.0), (0.0, 0.0), (0.0, 5.0)),
        ),
        _summary(
            fixture="b",
            winner_score=100.0,
            axis_ranges=((0.0, 5.0), (0.0, 5.0), (0.0, 0.0), (0.0, 5.0)),
        ),
    )
    # 1.0 + 1.0 + axis_collapse 50.0 = 52.0
    assert obj.evaluate(per_fixture) == pytest.approx(52.0)


def test_objective_axis_collapse_skipped_when_one_fixture_has_variance() -> None:
    obj = CalibrationObjective(baseline={"a": 100.0, "b": 100.0}, axis_collapse_penalty=50.0)
    per_fixture = (
        _summary(
            fixture="a",
            winner_score=100.0,
            axis_ranges=((0.0, 5.0), (0.0, 5.0), (0.0, 0.0), (0.0, 5.0)),
        ),
        _summary(
            fixture="b",
            winner_score=100.0,
            axis_ranges=((0.0, 5.0), (0.0, 5.0), (0.0, 7.0), (0.0, 5.0)),
        ),
    )
    # No penalty: container_respect has variance on b
    assert obj.evaluate(per_fixture) == pytest.approx(2.0)


def test_objective_zero_baseline_treated_as_one() -> None:
    """Baseline of 0 (perfect layout) is replaced with 1.0 to avoid division by zero."""
    obj = CalibrationObjective(baseline={"a": 0.0})
    per_fixture = (_summary(fixture="a", winner_score=5.0),)
    assert obj.evaluate(per_fixture) == pytest.approx(5.0)


def test_objective_inf_winner_score_propagates() -> None:
    """An over_hard_cap candidate (score=inf) makes the calibration scalar inf."""
    obj = CalibrationObjective(baseline={"a": 100.0})
    per_fixture = (_summary(fixture="a", winner_score=math.inf),)
    assert obj.evaluate(per_fixture) == math.inf


def test_objective_missing_baseline_for_fixture_raises() -> None:
    obj = CalibrationObjective(baseline={"other": 100.0})
    per_fixture = (_summary(fixture="a", winner_score=100.0),)
    with pytest.raises(KeyError, match="a"):
        obj.evaluate(per_fixture)


def test_calibration_objective_no_penalty_when_aspect_within_tolerance() -> None:
    """winner_aspect_deviation below threshold adds zero penalty."""
    obj = CalibrationObjective(
        baseline={"a": 100.0},
        canvas_aspect_penalty=5.0,
        canvas_aspect_threshold=0.3,
    )
    per_fixture = (_summary(fixture="a", winner_score=100.0, winner_aspect_deviation=0.2),)
    # 100/100 = 1.0; deviation 0.2 < threshold 0.3 → no penalty
    assert obj.evaluate(per_fixture) == pytest.approx(1.0)


def test_calibration_objective_adds_penalty_when_aspect_far_off() -> None:
    """winner_aspect_deviation beyond threshold contributes canvas_aspect_penalty * excess."""
    obj = CalibrationObjective(
        baseline={"a": 100.0},
        canvas_aspect_penalty=5.0,
        canvas_aspect_threshold=0.3,
    )
    per_fixture = (_summary(fixture="a", winner_score=100.0, winner_aspect_deviation=0.8),)
    # ratio=1.0; excess = 0.8 - 0.3 = 0.5; penalty = 5.0 * 0.5 = 2.5; total = 3.5
    assert obj.evaluate(per_fixture) == pytest.approx(3.5)


def test_calibration_objective_canvas_aspect_penalty_zero_disables() -> None:
    """Setting canvas_aspect_penalty=0 produces no additional penalty regardless of deviation."""
    obj = CalibrationObjective(
        baseline={"a": 100.0},
        canvas_aspect_penalty=0.0,
        canvas_aspect_threshold=0.3,
    )
    per_fixture = (_summary(fixture="a", winner_score=100.0, winner_aspect_deviation=0.99),)
    # ratio=1.0; penalty disabled → total = 1.0
    assert obj.evaluate(per_fixture) == pytest.approx(1.0)
