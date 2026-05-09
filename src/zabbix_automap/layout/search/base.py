"""LayoutSearchStrategy Protocol — pluggable iterative layout search."""

from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from zabbix_automap.contracts import (
    RendererCapabilities,
    SearchBudget,
    SearchResult,
    TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget
from zabbix_automap.layout.scoring import GeometryScorer

Scope = Literal["client", "admin", "unscoped"]


@runtime_checkable
class LayoutSearchStrategy(Protocol):
    """Pluggable iterative layout search; explores parameters and picks the best scoring layout."""

    name: str

    def search(
        self,
        tree: TopologyTree,
        *,
        scope: Scope,
        capabilities: RendererCapabilities,
        canvas: CanvasTarget,
        scorer: GeometryScorer,
        budget: SearchBudget | None,
    ) -> SearchResult:
        """Explore candidates within ``budget`` and return the best ``SearchResult``."""
