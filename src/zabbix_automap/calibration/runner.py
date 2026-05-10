"""CalibrationRunner — orchestrates fixture evaluation + optimizer + JSON export.

The runner's ``per_fixture_evaluator`` callable is the seam where
production wiring (Pipeline + FakeMonitoringSource + CapturingMapRenderer)
plugs in. Tests inject a synthetic evaluator to exercise the orchestrator
in isolation.
"""

from __future__ import annotations

import dataclasses
import random
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from zabbix_automap.calibration.base import Calibrator
from zabbix_automap.calibration.contracts import (
    CalibrationCandidate,
    CalibrationResult,
    FixtureRunSummary,
    ValidationReport,
    WeightSearchSpace,
)
from zabbix_automap.calibration.fixture import FixtureSpec
from zabbix_automap.calibration.objective import CalibrationObjective
from zabbix_automap.contracts.scoring import ScoreWeights

PerFixtureEvaluator = Callable[[ScoreWeights, str], FixtureRunSummary]


@dataclass
class CalibrationRunner:
    """Orchestrator: fixtures + objective + evaluator -> CalibrationResult."""

    fixtures: tuple[FixtureSpec, ...]
    objective: CalibrationObjective
    per_fixture_evaluator: PerFixtureEvaluator

    def __post_init__(self) -> None:
        """Validate that at least one fixture was supplied."""
        if not self.fixtures:
            raise ValueError("CalibrationRunner: fixtures must be non-empty")

    def run(
        self,
        *,
        calibrator: Calibrator,
        space: WeightSearchSpace,
        budget: int,
        top_k: int = 5,
        rng: random.Random | None = None,
    ) -> CalibrationResult:
        """Run the calibrator; the per-fixture evaluator is invoked per candidate."""

        def objective_fn(weights: ScoreWeights) -> CalibrationCandidate:
            per_fixture = tuple(self.per_fixture_evaluator(weights, f.name) for f in self.fixtures)
            value = self.objective.evaluate(per_fixture)
            return CalibrationCandidate(
                weights=weights,
                objective_value=value,
                per_fixture=per_fixture,
            )

        return calibrator.search(
            space=space,
            budget=budget,
            objective_fn=objective_fn,
            top_k=top_k,
            rng=rng,
        )

    @staticmethod
    def to_json_dict(result: CalibrationResult) -> dict[str, Any]:
        """Convert a CalibrationResult to a JSON-serialisable dict."""
        return {
            "strategy": result.strategy,
            "iteration_count": result.iteration_count,
            "duration_seconds": result.duration_seconds,
            "space": dataclasses.asdict(result.space),
            "top_candidates": [_candidate_to_dict(c) for c in result.top_candidates],
            "validation_reports": [_validation_to_dict(v) for v in result.validation_reports],
        }


def _candidate_to_dict(candidate: CalibrationCandidate) -> dict[str, Any]:
    """Serialise one CalibrationCandidate (weights + per-fixture trace)."""
    return {
        "weights": dataclasses.asdict(candidate.weights),
        "objective_value": candidate.objective_value,
        "per_fixture": [
            {
                "fixture": s.fixture,
                "winner_score": s.winner_score,
                "winner_objectives": dataclasses.asdict(s.winner_objectives),
                "pareto_size": s.pareto_size,
                "pareto_axis_ranges": [list(r) for r in s.pareto_axis_ranges],
                "winner_aspect_deviation": s.winner_aspect_deviation,
            }
            for s in candidate.per_fixture
        ],
    }


def _validation_to_dict(report: ValidationReport) -> dict[str, Any]:
    """Serialise one ValidationReport."""
    return {
        "fixture": report.fixture,
        "weights": dataclasses.asdict(report.weights),
        "in_memory_overlap_px": report.in_memory_overlap_px,
        "dom_overlap_px": report.dom_overlap_px,
        "drift_ratio": report.drift_ratio,
        "icon_count_match": report.icon_count_match,
        "label_count_match": report.label_count_match,
        "passed": report.passed,
    }
