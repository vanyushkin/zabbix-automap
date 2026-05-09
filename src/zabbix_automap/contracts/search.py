"""Layout-search contracts: budget, candidate, result."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from zabbix_automap.contracts.layout import LayoutResult
from zabbix_automap.contracts.scoring import Metrics

StoppedReason = Literal["early_exit", "plateau", "budget", "exhausted"]


@dataclass(frozen=True)
class SearchBudget:
    max_iterations: int = 16
    early_exit_score: float = 0.0
    plateau_iterations: int = 3
    wall_clock_seconds: float | None = None


@dataclass(frozen=True)
class IterationCandidate:
    layout: LayoutResult
    layout_params: tuple[tuple[str, object], ...]
    routing_strategy: str
    score: float
    metrics: Metrics


@dataclass(frozen=True)
class SearchResult:
    winner: IterationCandidate
    history: tuple[IterationCandidate, ...]
    stopped_reason: StoppedReason
