"""CalibrationRunner end-to-end with mocked Pipeline-level evaluation."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest
import yaml

from zabbix_automap.calibration.contracts import (
    FixtureRunSummary,
    WeightSearchSpace,
)
from zabbix_automap.calibration.fixture import load_fixtures
from zabbix_automap.calibration.objective import CalibrationObjective
from zabbix_automap.calibration.random_search import RandomSearchCalibrator
from zabbix_automap.calibration.runner import CalibrationRunner
from zabbix_automap.contracts import ObjectiveVector
from zabbix_automap.contracts.scoring import ScoreWeights


@pytest.fixture
def small_fixture_dir(tmp_path: Path) -> Path:
    """Two trivial fixture YAMLs that the synthetic evaluator below ignores."""
    minimal = {"source": {"type": "zabbix"}}
    (tmp_path / "fixture_a.yaml").write_text(yaml.safe_dump(minimal), encoding="utf-8")
    (tmp_path / "fixture_b.yaml").write_text(yaml.safe_dump(minimal), encoding="utf-8")
    return tmp_path


def _synthetic_per_fixture_evaluator(
    weights: ScoreWeights,
    fixture_name: str,
) -> FixtureRunSummary:
    """Synthetic evaluator: winner_score = weights.crossings * (1 + len(name)/10)."""
    return FixtureRunSummary(
        fixture=fixture_name,
        winner_score=weights.crossings * (1.0 + len(fixture_name) / 10.0),
        winner_objectives=ObjectiveVector(
            link_clarity=weights.crossings,
            label_clarity=0.0,
            container_respect=0.0,
            canvas_fit=0.0,
        ),
        pareto_size=2,
        pareto_axis_ranges=((0.0, weights.crossings), (0.0, 1.0), (0.0, 1.0), (0.0, 1.0)),
    )


def test_runner_end_to_end_random_search(small_fixture_dir: Path) -> None:
    fixtures = load_fixtures(small_fixture_dir)
    objective = CalibrationObjective(
        baseline={"fixture_a": 100.0, "fixture_b": 100.0},
    )
    runner = CalibrationRunner(
        fixtures=fixtures,
        objective=objective,
        per_fixture_evaluator=_synthetic_per_fixture_evaluator,
    )
    result = runner.run(
        calibrator=RandomSearchCalibrator(),
        space=WeightSearchSpace(),
        budget=8,
        top_k=3,
        rng=random.Random(42),
    )
    assert result.iteration_count == 8
    assert len(result.top_candidates) == 3
    assert result.strategy == "random"
    # Each candidate must have a per-fixture summary for both fixtures
    for cand in result.top_candidates:
        assert {s.fixture for s in cand.per_fixture} == {"fixture_a", "fixture_b"}


def test_runner_top_candidates_ordered_by_objective(small_fixture_dir: Path) -> None:
    fixtures = load_fixtures(small_fixture_dir)
    objective = CalibrationObjective(
        baseline={"fixture_a": 100.0, "fixture_b": 100.0},
    )
    runner = CalibrationRunner(
        fixtures=fixtures,
        objective=objective,
        per_fixture_evaluator=_synthetic_per_fixture_evaluator,
    )
    result = runner.run(
        calibrator=RandomSearchCalibrator(),
        space=WeightSearchSpace(),
        budget=10,
        top_k=10,
        rng=random.Random(42),
    )
    values = [c.objective_value for c in result.top_candidates]
    assert values == sorted(values)


def test_runner_empty_fixtures_raises() -> None:
    with pytest.raises(ValueError, match="fixtures"):
        CalibrationRunner(
            fixtures=(),
            objective=CalibrationObjective(baseline={}),
            per_fixture_evaluator=_synthetic_per_fixture_evaluator,
        )


def test_runner_to_json_dict_roundtrip(small_fixture_dir: Path) -> None:
    """to_json_dict produces a JSON-serializable shape."""
    fixtures = load_fixtures(small_fixture_dir)
    objective = CalibrationObjective(
        baseline={"fixture_a": 100.0, "fixture_b": 100.0},
    )
    runner = CalibrationRunner(
        fixtures=fixtures,
        objective=objective,
        per_fixture_evaluator=_synthetic_per_fixture_evaluator,
    )
    result = runner.run(
        calibrator=RandomSearchCalibrator(),
        space=WeightSearchSpace(),
        budget=4,
        top_k=2,
        rng=random.Random(42),
    )
    payload = runner.to_json_dict(result)
    serialised = json.dumps(payload)  # must not raise
    parsed = json.loads(serialised)
    assert parsed["strategy"] == "random"
    assert parsed["iteration_count"] == 4
    assert len(parsed["top_candidates"]) == 2
    assert "weights" in parsed["top_candidates"][0]
    assert "objective_value" in parsed["top_candidates"][0]
