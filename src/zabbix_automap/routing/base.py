"""EdgeRouter Protocol — pluggable post-Layout edge routing strategies.

Mutates the post-layout HierarchyTree in place by inserting
``NodeType.WAYPOINT`` nodes and replacing each labeled logical link with
a polyline of segments through those waypoints. Topology rules and
contracts are not affected.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from zabbix_automap.contracts import LayoutResult


@runtime_checkable
class EdgeRouter(Protocol):
    """Routes the link list of a ``LayoutResult`` through waypoint nodes."""

    name: str

    def route(self, layout: LayoutResult) -> LayoutResult:
        """Mutate ``layout.tree`` in place to insert waypoints and rewrite
        the link list as polyline segments. Returns the same ``LayoutResult``
        (the caller chains on the return value)."""
