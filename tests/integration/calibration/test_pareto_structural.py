"""Structural Pareto-front contracts on canonical fixtures.

Sub-project 2 introduced ``ObjectiveVector`` (4 axes) and the
``SearchResult.pareto_front`` observability surface. This test asserts that
the production-pipeline output preserves the contract on every fixture:

1. ``winner_score`` equals the sum of the four ``ObjectiveVector`` axes
   (math identity from ``test_score_equals_objectives_total_*``).
2. The Pareto front contains at least the winner — never empty unless every
   candidate hit the canvas hard-cap (degenerate case).
3. At least one fixture must surface non-trivial cross-axis trade-offs
   (``pareto_size >= 2``); a global collapse to singleton fronts indicates
   the search isn't exploring meaningfully.

Without these checks, a future regression that silently breaks Pareto
observability (e.g. always returning a length-1 front, or breaking the
math identity) would slip through.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from zabbix_automap.calibration.cli_glue import evaluate_fixture
from zabbix_automap.contracts.scoring import ScoreWeights

_FIXTURES_DIR = Path("tests/integration/fixtures")
_FIXTURES = sorted(_FIXTURES_DIR.glob("*.yaml"))


@pytest.mark.parametrize("fixture_path", _FIXTURES, ids=lambda p: p.stem)
def test_objective_total_equals_winner_score(fixture_path: Path) -> None:
    """Math identity (sub-project 2): ``objectives.total() == winner_score``."""
    summary = evaluate_fixture(fixture_path, fixture_path.stem, ScoreWeights())
    total = summary.winner_objectives.total()
    assert total == pytest.approx(summary.winner_score, rel=1e-6), (
        f"{fixture_path.name}: objectives.total()={total} != winner_score={summary.winner_score}"
    )


@pytest.mark.parametrize("fixture_path", _FIXTURES, ids=lambda p: p.stem)
def test_pareto_front_non_empty(fixture_path: Path) -> None:
    """Non-degenerate fixtures must have a non-empty Pareto front."""
    summary = evaluate_fixture(fixture_path, fixture_path.stem, ScoreWeights())
    # pareto_size accumulates across maps in the fixture; >= 1 means at least
    # one map yielded a non-empty front (i.e. its winner is non-degenerate).
    assert summary.pareto_size >= 1, (
        f"{fixture_path.name}: pareto_size=0 across all maps — every candidate over_hard_cap?"
    )


def test_at_least_one_fixture_has_visible_tradeoffs() -> None:
    """Globally, at least one fixture must surface cross-axis trade-offs.

    If every fixture's pareto_front collapsed to size 1, the search isn't
    finding multiple non-dominated layouts anywhere — strong signal that
    the search loop or scorer is broken.
    """
    summaries = [evaluate_fixture(p, p.stem, ScoreWeights()) for p in _FIXTURES]
    pareto_sizes = [s.pareto_size for s in summaries]
    assert max(pareto_sizes) >= 2, (
        f"No fixture has pareto_size >= 2; all collapsed to singletons. "
        f"sizes={dict(zip([p.stem for p in _FIXTURES], pareto_sizes, strict=True))}"
    )
