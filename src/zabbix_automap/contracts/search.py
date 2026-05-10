"""Layout-search contracts: budget, candidate, result."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from zabbix_automap.contracts.layout import LayoutResult
from zabbix_automap.contracts.pareto import ObjectiveVector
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
    """Stopping conditions for a layout search (iterations, plateau, wall clock).

    ``early_exit_score`` semantics: a strategy exits early when any
    candidate scores ``<= early_exit_score``. Lower scores are better
    (the scorer sums weighted penalties; 0.0 is the unreachable perfect
    layout). The default ``0.0`` therefore disables early-exit in
    practice — pass a finite positive value to enable.
    """

    max_iterations: int = 16
    early_exit_score: float = 0.0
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
    objectives: ObjectiveVector


@dataclass(frozen=True)
class SearchResult:
    """Output of a layout search: winning candidate, full history, stop reason."""

    winner: IterationCandidate
    history: tuple[IterationCandidate, ...]
    stopped_reason: StoppedReason
    pareto_front: tuple[IterationCandidate, ...]
    # Wall-clock seconds spent in this search invocation (start → result returned).
    wall_clock_seconds: float = 0.0
    # T12: human-readable warnings raised during search (e.g. "all candidates exceeded
    # canvas hard cap"). Empty tuple = clean run.
    warnings: tuple[str, ...] = ()
