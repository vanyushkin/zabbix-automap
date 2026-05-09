"""Calibration contracts: dataclass shape + invariants."""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from zabbix_automap.calibration.contracts import (
    CalibrationCandidate,
    CalibrationResult,
    FixtureRunSummary,
    ValidationReport,
    WeightSearchSpace,
)
from zabbix_automap.contracts import ObjectiveVector
from zabbix_automap.contracts.scoring import ScoreWeights


def test_weight_search_space_defaults_have_seven_axes() -> None:
    space = WeightSearchSpace()
    assert space.crossings == (50.0, 1000.0)
    assert space.label_overlap == (0.5, 4.0)
    assert space.aspect_penalty == (1000.0, 10000.0)
    assert space.canvas_growth == (1000.0, 10000.0)
    assert space.edge_overlap == (10.0, 200.0)
    assert space.container_label_overlap == (1.0, 16.0)
    assert space.container_border_cross == (100.0, 2000.0)


def test_weight_search_space_rejects_inverted_bounds() -> None:
    with pytest.raises(ValueError, match="crossings"):
        WeightSearchSpace(crossings=(100.0, 50.0))


def test_weight_search_space_rejects_negative_min() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        WeightSearchSpace(crossings=(-1.0, 50.0))


def test_weight_search_space_is_frozen() -> None:
    space = WeightSearchSpace()
    with pytest.raises(FrozenInstanceError):
        space.crossings = (1.0, 2.0)  # type: ignore[misc]


def test_fixture_run_summary_is_frozen() -> None:
    summary = FixtureRunSummary(
        fixture="x.yaml",
        winner_score=10.0,
        winner_objectives=ObjectiveVector(1.0, 2.0, 3.0, 4.0),
        pareto_size=3,
        pareto_axis_ranges=((0.0, 5.0), (1.0, 2.0), (3.0, 3.0), (0.0, 4.0)),
    )
    with pytest.raises(FrozenInstanceError):
        summary.fixture = "y.yaml"  # type: ignore[misc]


def test_calibration_candidate_is_frozen() -> None:
    weights = ScoreWeights()
    cand = CalibrationCandidate(
        weights=weights,
        objective_value=1.5,
        per_fixture=(),
    )
    with pytest.raises(FrozenInstanceError):
        cand.objective_value = 0.0  # type: ignore[misc]


def test_calibration_result_is_frozen() -> None:
    result = CalibrationResult(
        top_candidates=(),
        iteration_count=0,
        strategy="random",
        duration_seconds=0.0,
        space=WeightSearchSpace(),
        validation_reports=(),
    )
    with pytest.raises(FrozenInstanceError):
        result.iteration_count = 1  # type: ignore[misc]


def test_validation_report_pass_threshold_field() -> None:
    report = ValidationReport(
        fixture="x.yaml",
        weights=ScoreWeights(),
        in_memory_overlap_px=100,
        dom_overlap_px=120,
        drift_ratio=0.2,
        icon_count_match=True,
        label_count_match=True,
        pass_threshold=True,
    )
    assert report.pass_threshold is True
    assert report.drift_ratio == pytest.approx(0.2)
