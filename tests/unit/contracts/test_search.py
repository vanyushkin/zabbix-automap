"""Contract tests for StoppedReason and SearchBudget defaults."""

from __future__ import annotations

import math
from typing import get_args

from zabbix_automap.contracts.search import SearchBudget, StoppedReason


def test_stopped_reason_has_five_values() -> None:
    values = set(get_args(StoppedReason))
    assert values == {"early_exit", "plateau", "wall_clock", "exhausted", "no_search"}


def test_search_budget_default_plateau_iterations_is_5() -> None:
    assert SearchBudget().plateau_iterations == 5


def test_search_budget_default_early_exit_score_is_inf() -> None:
    assert math.isinf(SearchBudget().early_exit_score)
    assert SearchBudget().early_exit_score > 0
