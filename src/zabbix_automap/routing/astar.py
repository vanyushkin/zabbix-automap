"""Stdlib A* orthogonal routing strategy (M5).

4-connected grid; per-step cost = 1 + bend_penalty * is_bend +
crossing_penalty * cell_already_on_polyline. heapq priority queue,
Manhattan heuristic. Multi-link orchestration sorts links by
descending Manhattan length so longer (more structurally important)
links get the best lanes; subsequent links treat prior polylines as
soft obstacles.

Task 2 lands the skeleton + registry entry. Tasks 3-7 wire the actual
search and multi-link orchestration.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from zabbix_automap.contracts import LayoutResult

logger = logging.getLogger(__name__)


@dataclass
class AStarRoutingStrategy:
    """A* edge routing on a 4-connected grid."""

    cell_size_ratio: int = 4
    bend_penalty: int = 2
    crossing_penalty: int = 10
    max_search_iters: int = 50_000

    name: str = "astar"

    def route(self, layout: LayoutResult) -> LayoutResult:
        if not layout.tree.links:
            return layout
        # Tasks 3-7 wire the actual search.
        return layout
