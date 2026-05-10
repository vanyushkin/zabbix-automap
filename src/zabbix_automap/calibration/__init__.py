"""Closed-loop calibration subsystem.

Promotes ad-hoc calibration scripts to a first-class CLI command.
Optimizers (Random / Grid / Bayesian) propose ScoreWeights candidates;
the runner evaluates each against a fixture set via the in-memory
production pipeline; the objective aggregator collapses per-fixture
SearchResult into a calibration scalar; an opt-in Playwright validator
catches drift between in-memory and rendered geometry.
"""

from zabbix_automap.calibration.contracts import (
    CalibrationCandidate,
    CalibrationResult,
    FixtureRunSummary,
    ValidationReport,
    WeightSearchSpace,
    load_default_space,
    load_search_space_from_yaml,
)

__all__ = [
    "CalibrationCandidate",
    "CalibrationResult",
    "FixtureRunSummary",
    "ValidationReport",
    "WeightSearchSpace",
    "load_default_space",
    "load_search_space_from_yaml",
]
