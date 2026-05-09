"""Typed contracts for the calibration subsystem.

WeightSearchSpace defines per-weight (min, max) bounds; the optimizer
samples within them. FixtureRunSummary digests one SearchResult per
fixture (winner score + ObjectiveVector + Pareto data). CalibrationCandidate
bundles a candidate ScoreWeights with the aggregated objective and the
per-fixture trace; CalibrationResult carries the top-K candidates plus
optional ValidationReport entries from the Playwright harness.
"""

from __future__ import annotations

from dataclasses import dataclass

from zabbix_automap.contracts import ObjectiveVector
from zabbix_automap.contracts.scoring import ScoreWeights

_AXIS_NAMES: tuple[str, ...] = (
    "crossings",
    "label_overlap",
    "aspect_penalty",
    "canvas_growth",
    "edge_overlap",
    "container_label_overlap",
    "container_border_cross",
)


@dataclass(frozen=True)
class WeightSearchSpace:
    """Per-weight (min, max) bounds for the 7 tunable ScoreWeights fields.

    Constants (canvas_growth_budget, canvas_hard_cap, edge_overlap_angle_tol_deg,
    edge_overlap_dist_tol_px) are not tuned by calibration — they're
    measurement constants.
    """

    crossings: tuple[float, float] = (50.0, 1000.0)
    label_overlap: tuple[float, float] = (0.5, 4.0)
    aspect_penalty: tuple[float, float] = (1000.0, 10000.0)
    canvas_growth: tuple[float, float] = (1000.0, 10000.0)
    edge_overlap: tuple[float, float] = (10.0, 200.0)
    container_label_overlap: tuple[float, float] = (1.0, 16.0)
    container_border_cross: tuple[float, float] = (100.0, 2000.0)

    def __post_init__(self) -> None:
        for name in _AXIS_NAMES:
            lo, hi = getattr(self, name)
            if lo < 0:
                raise ValueError(
                    f"WeightSearchSpace.{name} lower bound must be non-negative, got {lo}"
                )
            if hi <= lo:
                raise ValueError(
                    f"WeightSearchSpace.{name} bounds inverted: ({lo}, {hi})"
                )

    @classmethod
    def axis_names(cls) -> tuple[str, ...]:
        """Names of the 7 tuned axes, in canonical order."""
        return _AXIS_NAMES


@dataclass(frozen=True)
class FixtureRunSummary:
    """Per-fixture digest of a single SearchResult."""

    fixture: str
    winner_score: float
    winner_objectives: ObjectiveVector
    pareto_size: int
    pareto_axis_ranges: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class CalibrationCandidate:
    """One evaluated point in weight space."""

    weights: ScoreWeights
    objective_value: float
    per_fixture: tuple[FixtureRunSummary, ...]


@dataclass(frozen=True)
class ValidationReport:
    """One Playwright-validation result against a real Zabbix render."""

    fixture: str
    weights: ScoreWeights
    in_memory_overlap_px: int
    dom_overlap_px: int
    drift_ratio: float
    icon_count_match: bool
    label_count_match: bool
    pass_threshold: bool


@dataclass(frozen=True)
class CalibrationResult:
    """Output of a calibration run."""

    top_candidates: tuple[CalibrationCandidate, ...]
    iteration_count: int
    strategy: str
    duration_seconds: float
    space: WeightSearchSpace
    validation_reports: tuple[ValidationReport, ...]
