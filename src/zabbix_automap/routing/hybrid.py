"""HybridRoutingStrategy — per-link dispatch between gap_fill and astar.

Classifies each link via :func:`classify_link` and runs each sub-router on
the matching subset via the new ``route_subset`` Protocol method. Lane_track
is intentionally NOT in hybrid because lanes require a global allocation
pass; lane_track stays as a whole-layout strategy in the search.

The internal A* sub-router runs with ``use_cache=False`` to avoid the
cache-collision issue documented in :meth:`AStarRoutingStrategy.route_subset`
(the cache key spans the whole layout; a subset call could pick up stale
polylines for non-subset links).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from zabbix_automap.contracts import LayoutResult, TopologyLink
from zabbix_automap.routing._classify import LinkClass, classify_link
from zabbix_automap.routing.astar import AStarRoutingStrategy
from zabbix_automap.routing.gap_fill import GapFillStrategy


@dataclass
class HybridRoutingStrategy:
    """Per-link dispatcher: short_local -> gap_fill, long/cross -> astar."""

    name: str = "hybrid"
    astar_cell_size_ratio: int = 8
    astar_bend_penalty: int = 2

    def route(self, layout: LayoutResult) -> LayoutResult:
        """Route every labeled link via per-class dispatch."""
        return self.route_subset(layout, layout.tree.links)

    def route_subset(
        self,
        layout: LayoutResult,
        links: Sequence[TopologyLink],
    ) -> LayoutResult:
        """Dispatch ``links`` to gap_fill (short_local) or astar (long/cross)."""
        if not links:
            return layout

        local: list[TopologyLink] = []
        cross: list[TopologyLink] = []
        for link in links:
            if classify_link(link, layout) == LinkClass.SHORT_LOCAL:
                local.append(link)
            else:
                cross.append(link)

        if local:
            layout = GapFillStrategy().route_subset(layout, local)
        if cross:
            astar = AStarRoutingStrategy(
                cell_size_ratio=self.astar_cell_size_ratio,
                bend_penalty=self.astar_bend_penalty,
                use_cache=False,
            )
            layout = astar.route_subset(layout, cross)
        return layout
