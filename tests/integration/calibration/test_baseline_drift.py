"""Baseline drift: production scoring on canonical fixtures stays close to the saved baseline.

The baseline (``tests/integration/calibration/baseline.json``) is a snapshot of
``evaluate_fixture(...)`` output with default ``ScoreWeights()`` for every
fixture in ``tests/integration/fixtures/``. When code changes affect layout or
scoring, the per-fixture ``winner_score`` will move. Small movements (±10%)
are within the noise of routing nondeterminism; larger movements are
flagged as drift the developer should investigate (and, if intentional,
update via ``scripts/regen-calibration-baseline``).

This test is the missing link that turns ``baseline.json`` from a passive
reference into an active regression net for the calibration subsystem.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from zabbix_automap.calibration.cli_glue import evaluate_fixture
from zabbix_automap.contracts.scoring import ScoreWeights

# Per-fixture tolerance: scoring is stable; layout choice is mostly deterministic
# but routing fall-backs and grid quantisation produce small jitter. 10% is wide
# enough to absorb that jitter; tighter than 10% catches real regressions.
DRIFT_TOLERANCE_RATIO = 0.10

_BASELINE_PATH = Path("tests/integration/calibration/baseline.json")
_FIXTURES_DIR = Path("tests/integration/fixtures")


def _load_baseline() -> dict[str, dict[str, float]]:
    if not _BASELINE_PATH.exists():
        pytest.skip(f"baseline missing: {_BASELINE_PATH}; run scripts/regen-calibration-baseline")
    payload: dict[str, dict[str, float]] = json.loads(_BASELINE_PATH.read_text(encoding="utf-8"))
    return payload


_BASELINE = _load_baseline() if _BASELINE_PATH.exists() else {}


@pytest.mark.parametrize("fixture_yaml", sorted(_BASELINE.keys()) if _BASELINE else [])
def test_winner_score_within_tolerance(fixture_yaml: str) -> None:
    """``winner_score`` for each canonical fixture stays within ±10% of baseline."""
    expected = _BASELINE[fixture_yaml]["winner_score"]
    fixture_path = _FIXTURES_DIR / fixture_yaml
    if not fixture_path.exists():
        pytest.skip(f"fixture {fixture_yaml} missing — baseline references stale fixture set")
    summary = evaluate_fixture(fixture_path, fixture_path.stem, ScoreWeights())
    actual = summary.winner_score
    if expected == 0.0:
        assert actual == 0.0, f"{fixture_yaml}: baseline=0 but actual={actual}"
        return
    drift = abs(actual - expected) / expected
    assert drift <= DRIFT_TOLERANCE_RATIO, (
        f"{fixture_yaml}: winner_score drift {drift * 100:.1f}% > "
        f"{DRIFT_TOLERANCE_RATIO * 100:.0f}%. baseline={expected:.0f} actual={actual:.0f}. "
        f"If intentional, regenerate via scripts/regen-calibration-baseline."
    )


@pytest.mark.parametrize("fixture_yaml", sorted(_BASELINE.keys()) if _BASELINE else [])
def test_pareto_size_no_collapse(fixture_yaml: str) -> None:
    """Pareto-front size doesn't collapse below half of baseline.

    A sudden drop (e.g. baseline=8, actual=1) signals a search-loop or
    scorer regression that hides cross-axis trade-offs. Growth is allowed
    — wider budgets and new strategies legitimately expand the front.
    """
    expected = _BASELINE[fixture_yaml]["pareto_size"]
    fixture_path = _FIXTURES_DIR / fixture_yaml
    if not fixture_path.exists():
        pytest.skip(f"fixture {fixture_yaml} missing")
    summary = evaluate_fixture(fixture_path, fixture_path.stem, ScoreWeights())
    actual = summary.pareto_size
    floor = max(1, expected // 2)
    assert actual >= floor, (
        f"{fixture_yaml}: pareto_size collapsed to {actual} (floor={floor}, "
        f"baseline={expected}). Search-loop or scorer regression hiding trade-offs?"
    )
