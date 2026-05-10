"""EdgeRouter Protocol — pluggable post-Layout edge routing strategies.

Mutates the post-layout HierarchyTree in place by inserting
``NodeType.WAYPOINT`` nodes and replacing each labeled logical link with
a polyline of segments through those waypoints. Topology rules and
contracts are not affected.

Failure semantics (contract): if a link cannot be routed (no path, no
free label slot) or a precondition the strategy needs is missing, the
strategy MUST leave that link unchanged in the output ``LayoutResult``
(no waypoints, no segments) and emit a ``logger.warning``. Skipping the
link is a documented fallback; downstream consumers (Zabbix sysmap
renderer) draw plain straight lines for unmodified links.

A strategy invoked with a layout that violates a hard precondition
(e.g. LaneTrack requires ``lane_strategy='reserved'`` upstream) MUST
raise :class:`RoutingPreconditionError` rather than silently returning
the unchanged layout. The production search loop filters out
incompatible (lane_strategy, routing) pairs and never invokes a
strategy on an unsupported layout.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from zabbix_automap.contracts import LayoutResult, TopologyLink


class RoutingPreconditionError(RuntimeError):
    """Raised when a routing strategy is invoked on a layout that violates a hard precondition."""


@runtime_checkable
class EdgeRouter(Protocol):
    """Routes the link list of a ``LayoutResult`` through waypoint nodes."""

    name: str

    def route(self, layout: LayoutResult) -> LayoutResult:
        """Materialise waypoints + segment chains for every labeled link.

        Per the module docstring's failure semantics, links that cannot be
        routed are returned unchanged with a logged warning; missing
        preconditions raise :class:`RoutingPreconditionError`.

        Equivalent to ``route_subset(layout, layout.tree.links)``.
        """

    def route_subset(
        self,
        layout: LayoutResult,
        links: Sequence[TopologyLink],
    ) -> LayoutResult:
        """Route only the supplied subset of links; ignore others.

        Used by :class:`HybridRoutingStrategy` to dispatch different
        per-link routing strategies in a single layout pass. The standard
        ``route(layout)`` is equivalent to
        ``route_subset(layout, layout.tree.links)``.
        """
