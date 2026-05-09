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

import heapq
import logging
from dataclasses import dataclass

from zabbix_automap.contracts import LayoutResult
from zabbix_automap.routing._bitmap import ObstacleBitmap
from zabbix_automap.routing._grid import GridCoord, is_bend, neighbors_4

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

    def _astar_path(
        self,
        bitmap: ObstacleBitmap,
        src: tuple[int, int],
        tgt: tuple[int, int],
        *,
        soft_obstacles: set[tuple[int, int]] | None = None,
    ) -> list[tuple[int, int]] | None:
        """Return the cheapest 4-connected polyline from src to tgt cell.

        soft_obstacles: cells already used by prior polylines; passing
        through them costs ``crossing_penalty`` extra, but is allowed.
        Returns None when no path exists or max_search_iters is exceeded.
        """
        soft = soft_obstacles or set()
        src_cell = GridCoord(*src)
        tgt_cell = GridCoord(*tgt)

        # Endpoints must be reachable: don't bail if obstacle-marked, but
        # neighbors-of-neighbors must respect the bitmap.
        open_heap: list[tuple[int, int, GridCoord, tuple[int, int] | None]] = []
        counter = 0
        heapq.heappush(
            open_heap,
            (_manhattan(src_cell, tgt_cell), counter, src_cell, None),
        )

        g_score: dict[GridCoord, int] = {src_cell: 0}
        came_from: dict[GridCoord, GridCoord] = {}
        iters = 0

        while open_heap:
            if iters >= self.max_search_iters:
                logger.warning(
                    "astar: hit max_search_iters=%d for %s→%s",
                    self.max_search_iters,
                    src,
                    tgt,
                )
                return None
            iters += 1
            _f, _i, current, prev_dir = heapq.heappop(open_heap)
            if current == tgt_cell:
                return _reconstruct(came_from, current)

            for n in neighbors_4(current):
                # Hard obstacle: skip unless this is the target endpoint
                if n != tgt_cell and not bitmap.is_free_cell(n.cx, n.cy):
                    continue
                this_dir = (n.cx - current.cx, n.cy - current.cy)
                step_cost = 1
                if is_bend(prev_dir, this_dir):
                    step_cost += self.bend_penalty
                if (n.cx, n.cy) in soft:
                    step_cost += self.crossing_penalty

                tentative_g = g_score[current] + step_cost
                if tentative_g < g_score.get(n, 10**9):
                    g_score[n] = tentative_g
                    came_from[n] = current
                    f = tentative_g + _manhattan(n, tgt_cell)
                    counter += 1
                    heapq.heappush(open_heap, (f, counter, n, this_dir))

        return None


def _manhattan(a: GridCoord, b: GridCoord) -> int:
    return abs(a.cx - b.cx) + abs(a.cy - b.cy)


def _reconstruct(
    came_from: dict[GridCoord, GridCoord], current: GridCoord
) -> list[tuple[int, int]]:
    path: list[tuple[int, int]] = [(current.cx, current.cy)]
    while current in came_from:
        current = came_from[current]
        path.append((current.cx, current.cy))
    path.reverse()
    return path
