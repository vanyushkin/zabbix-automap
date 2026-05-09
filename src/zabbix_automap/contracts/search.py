"""Layout-search contracts: budget, candidate, result."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from zabbix_automap.contracts.layout import LayoutResult
from zabbix_automap.contracts.scoring import Metrics

StoppedReason = Literal[
    "early_exit",
    "plateau",
    "wall_clock",
    "exhausted",
    "no_search",
]


@dataclass(frozen=True)
class SearchBudget:
    """Stopping conditions for a layout search (iterations, plateau, wall clock)."""

    max_iterations: int = 16
    early_exit_score: float = float("inf")
    plateau_iterations: int = 5
    wall_clock_seconds: float | None = None


@dataclass(frozen=True)
class IterationCandidate:
    """One scored layout candidate produced during a search iteration."""

    layout: LayoutResult
    layout_params: tuple[tuple[str, object], ...]
    routing_strategy: str
    score: float
    metrics: Metrics


@dataclass(frozen=True)
class SearchResult:
    """Output of a layout search: winning candidate, full history, stop reason."""

    winner: IterationCandidate
    history: tuple[IterationCandidate, ...]
    stopped_reason: StoppedReason
