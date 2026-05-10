"""Calibration contracts: dataclass shape + invariants."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from zabbix_automap.calibration.contracts import (
    CalibrationCandidate,
    CalibrationResult,
    FixtureRunSummary,
    ValidationReport,
    WeightSearchSpace,
    load_default_space,
    load_search_space_from_yaml,
)
from zabbix_automap.contracts import ObjectiveVector
from zabbix_automap.contracts.scoring import ScoreWeights


def test_weight_search_space_defaults_have_eleven_axes() -> None:
    # K1: widened bounds — verify the updated K1 defaults are applied.
    space = WeightSearchSpace()
    assert space.crossings == (10.0, 10000.0)
    assert space.host_label_overlap == (0.1, 50.0)
    assert space.aspect_penalty == (10000.0, 500000.0)
    assert space.canvas_growth == (100.0, 50000.0)
    assert space.edge_overlap == (0.1, 500.0)
    assert space.container_label_overlap == (0.5, 200.0)
    assert space.container_border_cross == (10.0, 5000.0)
    assert space.cluster_aspect_penalty == (0.1, 5000.0)
    assert space.icon_label_overlap == (0.1, 50.0)
    assert space.parent_fill_penalty == (0.1, 5000.0)
    assert space.link_label_overlap == (0.1, 50.0)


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


def test_validation_report_passed_field() -> None:
    report = ValidationReport(
        fixture="x.yaml",
        weights=ScoreWeights(),
        in_memory_overlap_px=100,
        dom_overlap_px=120,
        drift_ratio=0.2,
        icon_count_match=True,
        label_count_match=True,
        passed=True,
    )
    assert report.passed is True
    assert report.drift_ratio == pytest.approx(0.2)


def test_load_search_space_from_yaml(tmp_path: Path) -> None:
    yaml = tmp_path / "space.yaml"
    yaml.write_text(
        "crossings: [10.0, 20.0]\n"
        "host_label_overlap: [0.5, 4.0]\n"
        "aspect_penalty: [10000.0, 200000.0]\n"
        "canvas_growth: [1000.0, 10000.0]\n"
        "edge_overlap: [10.0, 200.0]\n"
        "container_label_overlap: [1.0, 16.0]\n"
        "container_border_cross: [100.0, 2000.0]\n"
        "cluster_aspect_penalty: [10.0, 1000.0]\n"
        "icon_label_overlap: [1.0, 20.0]\n"
        "parent_fill_penalty: [10.0, 1000.0]\n"
        "link_label_overlap: [1.0, 20.0]\n"
        "child_overflow_penalty: [10.0, 10000.0]\n"
        "host_outside_container_penalty: [1000.0, 200000.0]\n"
        "scale_floor_penalty: [100000.0, 5000000.0]\n",  # G5
        encoding="utf-8",
    )
    space = load_search_space_from_yaml(yaml)
    assert space.crossings == (10.0, 20.0)


def test_load_search_space_missing_axis_raises(tmp_path: Path) -> None:
    yaml = tmp_path / "incomplete.yaml"
    yaml.write_text("crossings: [10.0, 20.0]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing axis"):
        load_search_space_from_yaml(yaml)


def test_load_search_space_bad_bounds_shape_raises(tmp_path: Path) -> None:
    yaml = tmp_path / "malformed.yaml"
    yaml.write_text(
        "crossings: 50.0\n"  # not a list
        "host_label_overlap: [0.5, 4.0]\n"
        "aspect_penalty: [10000.0, 200000.0]\n"
        "canvas_growth: [1000.0, 10000.0]\n"
        "edge_overlap: [10.0, 200.0]\n"
        "container_label_overlap: [1.0, 16.0]\n"
        "container_border_cross: [100.0, 2000.0]\n"
        "cluster_aspect_penalty: [10.0, 1000.0]\n"
        "icon_label_overlap: [1.0, 20.0]\n"
        "parent_fill_penalty: [10.0, 1000.0]\n"
        "link_label_overlap: [1.0, 20.0]\n"
        "child_overflow_penalty: [10.0, 10000.0]\n"
        "host_outside_container_penalty: [1000.0, 200000.0]\n"
        "scale_floor_penalty: [100000.0, 5000000.0]\n",  # G5
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="2-element list"):
        load_search_space_from_yaml(yaml)


def test_load_default_space() -> None:
    space = load_default_space()
    # Must match the dataclass defaults.
    assert space == WeightSearchSpace()
