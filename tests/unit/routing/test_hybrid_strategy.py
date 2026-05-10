"""HybridRoutingStrategy: per-link dispatch between gap_fill and astar."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    LabelPlacement,
    NodeMetadata,
    NodeType,
    TopologyLink,
    TopologyTree,
)
from zabbix_automap.contracts.layout import Geometry, LayoutResult
from zabbix_automap.routing.hybrid import HybridRoutingStrategy


def _layout_with_mixed_links() -> LayoutResult:
    """Two hosts close (short_local) + one host far (long_cross_container)."""
    h1 = HierarchyNode(
        id="h1",
        label="h1",
        node_type=NodeType.HOST,
        children=[],
        metadata=NodeMetadata(),
        geometry=Geometry(x=0, y=0, width=64, height=64),
    )
    h2 = HierarchyNode(
        id="h2",
        label="h2",
        node_type=NodeType.HOST,
        children=[],
        metadata=NodeMetadata(),
        geometry=Geometry(x=100, y=0, width=64, height=64),
    )
    h3_far = HierarchyNode(
        id="h3",
        label="h3",
        node_type=NodeType.HOST,
        children=[],
        metadata=NodeMetadata(),
        geometry=Geometry(x=1500, y=500, width=64, height=64),
    )
    root = HierarchyNode(
        id="root",
        label="",
        node_type=NodeType.CONTAINER,
        children=[h1, h2, h3_far],
        metadata=NodeMetadata(),
    )
    short_link = TopologyLink(
        source_id="h1",
        target_id="h2",
        lca_node_id="root",
        in_metric=None,
        out_metric=None,
        label_placement=LabelPlacement.LINK_LINE,
    )
    long_link = TopologyLink(
        source_id="h1",
        target_id="h3",
        lca_node_id="root",
        in_metric=None,
        out_metric=None,
        label_placement=LabelPlacement.LINK_LINE,
    )
    return LayoutResult(
        tree=TopologyTree(root=root, links=[short_link, long_link]),
        canvas=Geometry(x=0, y=0, width=2000, height=1000),
        icon_size=64,
        scale=1.0,
    )


def test_hybrid_strategy_name() -> None:
    assert HybridRoutingStrategy().name == "hybrid"


def test_hybrid_routes_both_link_classes() -> None:
    """Hybrid produces a routed layout for a mixed-link input.

    The exact polyline shape depends on the sub-router; we just verify the
    strategy runs end-to-end without errors and returns a LayoutResult with
    connectivity preserved for both original links (h1->h2 and h1->h3).
    """
    strategy = HybridRoutingStrategy(use_cache=False)
    layout = _layout_with_mixed_links()
    result = strategy.route(layout)
    assert isinstance(result, LayoutResult)
    # Both links must still be reachable via connectivity — routers may expand
    # each link into a waypoint chain, so we check graph reachability.
    edges = {(lnk.source_id, lnk.target_id) for lnk in result.tree.links}

    def _reachable(start: str, goal: str) -> bool:
        visited: set[str] = {start}
        queue = [start]
        while queue:
            node = queue.pop(0)
            for src, tgt in edges:
                if src == node and tgt not in visited:
                    visited.add(tgt)
                    queue.append(tgt)
        return goal in visited

    assert _reachable("h1", "h2"), f"h1→h2 not reachable in link graph; edges={edges}"
    assert _reachable("h1", "h3"), f"h1→h3 not reachable in link graph; edges={edges}"


def test_hybrid_route_subset_empty_returns_unchanged() -> None:
    strategy = HybridRoutingStrategy(use_cache=False)
    layout = _layout_with_mixed_links()
    result = strategy.route_subset(layout, [])
    assert result is layout or result == layout
