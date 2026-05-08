"""LaneTrackStrategy — Manhattan polylines through reserved lanes.

Stub. Real implementation in Task 8.
"""

from __future__ import annotations

from zabbix_automap.contracts import LayoutResult


class LaneTrackStrategy:
    name: str = "lane_track"

    def route(self, layout: LayoutResult) -> LayoutResult:
        return layout
