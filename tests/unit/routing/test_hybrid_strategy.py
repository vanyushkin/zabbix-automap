"""HybridRoutingStrategy: per-link dispatch between gap_fill and astar."""

from __future__ import annotations

from collections.abc import Sequence
from unittest.mock import patch

from zabbix_automap.contracts import (
    HierarchyNode,
    LabelPlacement,
    NodeMetadata,
    NodeType,
    TopologyLink,
    TopologyTree,
)
from zabbix_automap.contracts.layout import Geometry, LayoutResult
from zabbix_automap.routing.astar import AStarRoutingStrategy
from zabbix_automap.routing.gap_fill import GapFillStrategy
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
    strategy = HybridRoutingStrategy()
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
    strategy = HybridRoutingStrategy()
    layout = _layout_with_mixed_links()
    result = strategy.route_subset(layout, [])
    assert result is layout or result == layout


# ---------------------------------------------------------------------------
# Hub-detection tests
# ---------------------------------------------------------------------------


def _build_hub_layout(*, degree: int, distance_px: int) -> LayoutResult:
    """One container with a hub + ``degree`` spokes, all within ``distance_px``.

    Hub is at (200, 200) with 24x24 icon.  Spokes are stacked vertically at
    x=200+distance_px so every hub-centre→spoke-centre Manhattan distance is
    exactly ``distance_px`` (horizontal, same y row for spoke 0, then +24 per
    subsequent row so they are distinct but still ≤ ``distance_px``).

    With ``distance_px=150`` and icon_size 24, spoke 0 is at horizontal
    distance 150 and spokes 1..N are slightly further diagonally but all
    ≤ ``distance_px``.  We keep them deliberately close so without hub
    detection they would all classify as SHORT_LOCAL.
    """
    icon = 24
    hub = HierarchyNode(
        id="hub",
        label="hub",
        node_type=NodeType.HOST,
        geometry=Geometry(x=200, y=200, width=icon, height=icon),
    )
    # Hub centre: (212, 212).  Spokes placed so Manhattan distance from hub
    # centre to spoke centre ≤ distance_px.
    # Spoke at (200 + distance_px, 200 + row*icon): centre at
    #   (212 + distance_px, 212 + row*icon)
    # Manhattan = distance_px + row*icon  ≤  distance_px  iff  row == 0.
    # For rows 1..N use x offset = distance_px - row*icon to keep ≤ boundary.
    spokes: list[HierarchyNode] = []
    links: list[TopologyLink] = []
    for i in range(degree):
        x_offset = distance_px - i * icon
        spoke = HierarchyNode(
            id=f"spoke{i}",
            label=f"spoke{i}",
            node_type=NodeType.HOST,
            geometry=Geometry(x=200 + x_offset, y=200 + i * icon, width=icon, height=icon),
        )
        spokes.append(spoke)
        links.append(
            TopologyLink(
                source_id="hub",
                target_id=f"spoke{i}",
                lca_node_id="container",
                in_metric=None,
                out_metric=None,
                label_placement=LabelPlacement.LINK_LINE,
            )
        )

    container = HierarchyNode(
        id="container",
        label="subnet",
        node_type=NodeType.CONTAINER,
        children=[hub, *spokes],
        geometry=Geometry(x=0, y=0, width=800, height=800),
    )
    root = HierarchyNode(
        id="root",
        label="",
        node_type=NodeType.CONTAINER,
        children=[container],
    )
    return LayoutResult(
        tree=TopologyTree(root=root, links=links),
        canvas=Geometry(x=0, y=0, width=800, height=800),
        icon_size=icon,
        scale=1.0,
    )


def test_hybrid_uses_astar_for_high_degree_hub() -> None:
    """When a node has degree >= 4 inside its container, hybrid routes its
    short-local links via astar to avoid the gap_fill starburst.

    We capture which links are dispatched to each sub-router rather than
    relying on waypoint insertion (both routers can produce straight-line
    output for unlabeled or trivially-routed links).
    """
    layout = _build_hub_layout(degree=5, distance_px=150)

    astar_links: list[TopologyLink] = []
    gap_fill_links: list[TopologyLink] = []

    _orig_astar = AStarRoutingStrategy.route_subset
    _orig_gap = GapFillStrategy.route_subset

    def _capture_astar(
        self: AStarRoutingStrategy,
        inner_layout: LayoutResult,
        links: Sequence[TopologyLink],
    ) -> LayoutResult:
        astar_links.extend(links)
        return _orig_astar(self, inner_layout, links)

    def _capture_gap(
        self: GapFillStrategy,
        inner_layout: LayoutResult,
        links: Sequence[TopologyLink],
    ) -> LayoutResult:
        gap_fill_links.extend(links)
        return _orig_gap(self, inner_layout, links)

    with (
        patch.object(AStarRoutingStrategy, "route_subset", _capture_astar),
        patch.object(GapFillStrategy, "route_subset", _capture_gap),
    ):
        HybridRoutingStrategy().route(layout)

    hub_astar = [lnk for lnk in astar_links if lnk.source_id == "hub" or lnk.target_id == "hub"]
    hub_gap = [lnk for lnk in gap_fill_links if lnk.source_id == "hub" or lnk.target_id == "hub"]
    assert len(hub_astar) >= 4, (
        f"Expected >=4 hub links routed via astar (hub degree=5 >= threshold 4), "
        f"got astar={len(hub_astar)} gap_fill={len(hub_gap)}. "
        f"gap_fill links: {[(lnk.source_id, lnk.target_id) for lnk in hub_gap]}"
    )


def test_hybrid_low_degree_node_still_uses_gap_fill() -> None:
    """Nodes with degree < 4 inside their container keep using gap_fill for
    short-local links (regression guard: hub-detection must not over-fire)."""
    layout = _build_hub_layout(degree=3, distance_px=150)

    gap_fill_links: list[TopologyLink] = []
    astar_links: list[TopologyLink] = []

    _orig_gap = GapFillStrategy.route_subset
    _orig_astar = AStarRoutingStrategy.route_subset

    def _capture_gap(
        self: GapFillStrategy,
        inner_layout: LayoutResult,
        links: Sequence[TopologyLink],
    ) -> LayoutResult:
        gap_fill_links.extend(links)
        return _orig_gap(self, inner_layout, links)

    def _capture_astar(
        self: AStarRoutingStrategy,
        inner_layout: LayoutResult,
        links: Sequence[TopologyLink],
    ) -> LayoutResult:
        astar_links.extend(links)
        return _orig_astar(self, inner_layout, links)

    with (
        patch.object(GapFillStrategy, "route_subset", _capture_gap),
        patch.object(AStarRoutingStrategy, "route_subset", _capture_astar),
    ):
        HybridRoutingStrategy().route(layout)

    hub_gap = [lnk for lnk in gap_fill_links if lnk.source_id == "hub" or lnk.target_id == "hub"]
    expected_degree = 3
    assert len(hub_gap) == expected_degree, (
        f"Expected all {expected_degree} low-degree hub links in gap_fill, "
        f"got {len(hub_gap)}. "
        f"astar got: {[(lnk.source_id, lnk.target_id) for lnk in astar_links]}"
    )
