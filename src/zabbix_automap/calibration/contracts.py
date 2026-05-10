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
from pathlib import Path

import yaml

from zabbix_automap.contracts import ObjectiveVector
from zabbix_automap.contracts.scoring import ScoreWeights

_AXIS_NAMES: tuple[str, ...] = (
    "crossings",
    "host_label_overlap",  # WAS: "label_overlap"
    "aspect_penalty",
    "canvas_growth",
    "edge_overlap",
    "container_label_overlap",
    "container_border_cross",
    "cluster_aspect_penalty",
    "icon_label_overlap",  # B2: icon × label overlap (closes cloud-on-label blind spot)
    "parent_fill_penalty",  # C2: per-parent dead-zone penalty
    "link_label_overlap",  # D2: NEW — link labels scored separately from host labels
    "child_overflow_penalty",  # G2: child container overflow area penalty
    "host_outside_container_penalty",  # G2: host/leaf outside-container penalty
    "scale_floor_penalty",  # G5: catastrophic penalty when layout scale < 0.5
)


@dataclass(frozen=True)
class WeightSearchSpace:
    """Per-weight (min, max) bounds for the 14 tunable ScoreWeights fields.

    Constants (canvas_growth_budget, canvas_hard_cap, edge_overlap_angle_tol_deg,
    edge_overlap_dist_tol_px) are not tuned by calibration — they're
    measurement constants.
    """

    # K1: widened bounds — J3 calibration hit 5/14 bounds; wider range lets
    # optimizer settle on definitive values. aspect_penalty also fixed: old
    # upper bound (200K) was below the actual default (220K) — a bug.
    crossings: tuple[float, float] = (10.0, 10000.0)
    host_label_overlap: tuple[float, float] = (0.1, 50.0)  # WAS: label_overlap
    aspect_penalty: tuple[float, float] = (10000.0, 500000.0)
    canvas_growth: tuple[float, float] = (100.0, 50000.0)
    edge_overlap: tuple[float, float] = (0.1, 500.0)
    container_label_overlap: tuple[float, float] = (0.5, 200.0)
    container_border_cross: tuple[float, float] = (10.0, 5000.0)
    cluster_aspect_penalty: tuple[float, float] = (0.1, 5000.0)
    icon_label_overlap: tuple[float, float] = (0.1, 50.0)  # B2
    parent_fill_penalty: tuple[float, float] = (0.1, 5000.0)  # C2
    link_label_overlap: tuple[float, float] = (0.1, 50.0)  # D2
    child_overflow_penalty: tuple[float, float] = (10.0, 10000.0)  # G2: child overflow area
    host_outside_container_penalty: tuple[float, float] = (1000.0, 200000.0)  # G2
    scale_floor_penalty: tuple[float, float] = (100_000.0, 5_000_000.0)  # G5: scale < 0.5 alarm

    def __post_init__(self) -> None:
        for name in _AXIS_NAMES:
            lo, hi = getattr(self, name)
            if lo < 0:
                raise ValueError(
                    f"WeightSearchSpace.{name} lower bound must be non-negative, got {lo}"
                )
            if hi <= lo:
                raise ValueError(f"WeightSearchSpace.{name} bounds inverted: ({lo}, {hi})")

    @classmethod
    def axis_names(cls) -> tuple[str, ...]:
        """Names of the 14 tuned axes, in canonical order."""
        return _AXIS_NAMES


@dataclass(frozen=True)
class FixtureRunSummary:
    """Per-fixture digest of a single SearchResult."""

    fixture: str
    winner_score: float
    winner_objectives: ObjectiveVector
    pareto_size: int
    pareto_axis_ranges: tuple[tuple[float, float], ...]
    # Mean aspect-deviation across the fixture's maps; 0 = perfect canvas-aspect fit
    winner_aspect_deviation: float = 0.0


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
    passed: bool


@dataclass(frozen=True)
class CalibrationResult:
    """Output of a calibration run."""

    top_candidates: tuple[CalibrationCandidate, ...]
    iteration_count: int
    strategy: str
    duration_seconds: float
    space: WeightSearchSpace
    validation_reports: tuple[ValidationReport, ...]


def load_search_space_from_yaml(path: Path) -> WeightSearchSpace:
    """Load a WeightSearchSpace from a YAML file.

    Each axis must appear; values must be a 2-element [min, max] list.
    Raises ValueError on malformed input.
    """
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected mapping at top level")
    kwargs: dict[str, tuple[float, float]] = {}
    for axis in _AXIS_NAMES:
        if axis not in data:
            raise ValueError(f"{path}: missing axis {axis!r}")
        bounds = data[axis]
        if not (isinstance(bounds, list) and len(bounds) == 2):
            raise ValueError(f"{path}: axis {axis!r} must be a 2-element list")
        kwargs[axis] = (float(bounds[0]), float(bounds[1]))
    return WeightSearchSpace(**kwargs)


def load_default_space() -> WeightSearchSpace:
    """Load the package-shipped ``default_space.yaml``."""
    return load_search_space_from_yaml(Path(__file__).parent / "default_space.yaml")
