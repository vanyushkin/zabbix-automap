"""Contract tests for StoppedReason and SearchBudget defaults."""

from __future__ import annotations

from typing import get_args

from zabbix_automap.contracts.search import SearchBudget, StoppedReason


def test_stopped_reason_has_five_values() -> None:
    values = set(get_args(StoppedReason))
    assert values == {"early_exit", "plateau", "wall_clock", "exhausted", "no_search"}


def test_search_budget_default_plateau_iterations_is_5() -> None:
    assert SearchBudget().plateau_iterations == 5


def test_search_budget_default_early_exit_score_is_zero() -> None:
    """Default 0.0 effectively disables early-exit: a strategy exits when any
    candidate scores ``<= early_exit_score`` (lower is better, 0.0 is the
    unreachable perfect layout). Setting the default to ``inf`` would invert
    the semantic — every score satisfies ``<= inf`` so early-exit would fire
    on iteration 1.
    """
    assert SearchBudget().early_exit_score == 0.0
