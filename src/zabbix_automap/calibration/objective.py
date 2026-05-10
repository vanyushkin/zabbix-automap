"""CalibrationObjective — aggregates per-fixture FixtureRunSummary into a single scalar.

Default formula: sum across fixtures of (winner_score / max(baseline[fixture], 1.0)).
Lower is better. Two optional additive penalties trigger weight pathologies:

- pareto_collapse_penalty: every fixture's front collapsed to a single
  candidate (search produced no visible cross-axis trade-offs anywhere).
- axis_collapse_penalty: at least one of the 4 ObjectiveVector axes has
  zero range across every fixture (the axis is unconditionally pinned;
  weights are ignoring its existence).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from zabbix_automap.calibration.contracts import FixtureRunSummary


@dataclass(frozen=True)
class CalibrationObjective:
    """Aggregator from per-fixture summaries to a single calibration scalar."""

    baseline: dict[str, float]
    pareto_collapse_penalty: float = 100.0
    axis_collapse_penalty: float = 50.0
    # Per-unit penalty applied to excess winner_aspect_deviation
    canvas_aspect_penalty: float = 5.0
    # Below this, no penalty (mirrors default canvas.aspect_tolerance)
    canvas_aspect_threshold: float = 0.3

    def evaluate(self, per_fixture: Sequence[FixtureRunSummary]) -> float:
        """Compute the calibration scalar for a per-fixture trace."""
        total = 0.0
        for summary in per_fixture:
            if summary.fixture not in self.baseline:
                raise KeyError(
                    f"CalibrationObjective.baseline missing entry for {summary.fixture!r}"
                )
            base = max(self.baseline[summary.fixture], 1.0)
            total += summary.winner_score / base

        for summary in per_fixture:
            excess = max(0.0, summary.winner_aspect_deviation - self.canvas_aspect_threshold)
            total += self.canvas_aspect_penalty * excess

        if self._all_pareto_singletons(per_fixture):
            total += self.pareto_collapse_penalty
        if self._any_axis_collapsed(per_fixture):
            total += self.axis_collapse_penalty

        return total

    @staticmethod
    def _all_pareto_singletons(per_fixture: Sequence[FixtureRunSummary]) -> bool:
        """Return True iff every fixture's Pareto front collapsed to a single candidate."""
        if not per_fixture:
            return False
        return all(s.pareto_size <= 1 for s in per_fixture)

    @staticmethod
    def _any_axis_collapsed(per_fixture: Sequence[FixtureRunSummary]) -> bool:
        """Return True iff at least one axis has zero range (lo==hi) across EVERY fixture."""
        if not per_fixture:
            return False
        # 4 axes by ObjectiveVector convention.
        for axis_idx in range(4):
            if all(
                s.pareto_axis_ranges[axis_idx][0] == s.pareto_axis_ranges[axis_idx][1]
                for s in per_fixture
            ):
                return True
        return False
