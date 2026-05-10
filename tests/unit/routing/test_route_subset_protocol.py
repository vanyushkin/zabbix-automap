"""EdgeRouter.route_subset Protocol parity with route(layout)."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    TopologyTree,
)
from zabbix_automap.contracts.lanes import LaneGrid
from zabbix_automap.contracts.layout import Geometry, LayoutResult
from zabbix_automap.routing.astar import AStarRoutingStrategy
from zabbix_automap.routing.gap_fill import GapFillStrategy
from zabbix_automap.routing.lane_track import LaneTrackStrategy


def _trivial_layout(*, with_lane_grid: bool = False) -> LayoutResult:
    root_metadata = NodeMetadata(
        lane_grid=LaneGrid(rows=(), cols=(), outer=()) if with_lane_grid else None,
    )
    root = HierarchyNode(
        id="root",
        label="",
        node_type=NodeType.CONTAINER,
        children=[
            HierarchyNode(
                id="h1",
                label="h1",
                node_type=NodeType.HOST,
                children=[],
                metadata=NodeMetadata(),
                geometry=Geometry(x=0, y=0, width=64, height=64),
            ),
            HierarchyNode(
                id="h2",
                label="h2",
                node_type=NodeType.HOST,
                children=[],
                metadata=NodeMetadata(),
                geometry=Geometry(x=200, y=0, width=64, height=64),
            ),
        ],
        metadata=root_metadata,
    )
    return LayoutResult(
        tree=TopologyTree(root=root, links=[]),
        canvas=Geometry(x=0, y=0, width=400, height=200),
        icon_size=64,
        scale=1.0,
    )


def test_astar_route_subset_empty_links_returns_unchanged() -> None:
    strategy = AStarRoutingStrategy(use_cache=False)
    layout = _trivial_layout()
    result = strategy.route_subset(layout, [])
    assert result is layout or result == layout


def test_gap_fill_route_subset_empty_links_returns_unchanged() -> None:
    strategy = GapFillStrategy()
    layout = _trivial_layout()
    result = strategy.route_subset(layout, [])
    assert result is layout or result == layout


def test_lane_track_route_subset_empty_links_returns_unchanged() -> None:
    strategy = LaneTrackStrategy()
    layout = _trivial_layout(with_lane_grid=True)
    result = strategy.route_subset(layout, [])
    assert result is layout or result == layout
