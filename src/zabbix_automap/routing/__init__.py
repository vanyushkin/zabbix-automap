"""Routing package — EdgeRouter Protocol + concrete strategy registry."""

from __future__ import annotations

from zabbix_automap.routing.astar import AStarRoutingStrategy
from zabbix_automap.routing.base import EdgeRouter
from zabbix_automap.routing.gap_fill import GapFillStrategy
from zabbix_automap.routing.lane_track import LaneTrackStrategy

ROUTERS: dict[str, type[EdgeRouter]] = {
    "lane_track": LaneTrackStrategy,
    "gap_fill": GapFillStrategy,
    "astar": AStarRoutingStrategy,
}

__all__ = [
    "AStarRoutingStrategy",
    "EdgeRouter",
    "GapFillStrategy",
    "LaneTrackStrategy",
    "ROUTERS",
]
