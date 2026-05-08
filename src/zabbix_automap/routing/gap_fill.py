"""GapFillStrategy — single label-host waypoint per labeled link.

Stub. Real implementation in Task 9.
"""

from __future__ import annotations

from zabbix_automap.contracts import LayoutResult


class GapFillStrategy:
    name: str = "gap_fill"

    def route(self, layout: LayoutResult) -> LayoutResult:
        return layout
