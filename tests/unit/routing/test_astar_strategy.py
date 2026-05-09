"""Tests for the stdlib A* routing strategy."""

from __future__ import annotations

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LayoutResult,
    NodeMetadata,
    NodeType,
    TopologyTree,
)
from zabbix_automap.routing import ROUTERS
from zabbix_automap.routing.astar import AStarRoutingStrategy
from zabbix_automap.routing.base import EdgeRouter


def _empty_layout() -> LayoutResult:
    """Minimal LayoutResult: a single root container with no children, no links."""
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[],
        metadata=NodeMetadata(kind="container", applied_rules=[]),
    )
    tree = TopologyTree(root=root, links=[])
    return LayoutResult(
        tree=tree,
        canvas=Geometry(x=0, y=0, width=400, height=300),
        icon_size=24,
        scale=1.0,
    )


def test_astar_registered_in_routers() -> None:
    assert "astar" in ROUTERS
    instance = ROUTERS["astar"]()
    assert isinstance(instance, EdgeRouter)


def test_astar_has_name_attribute() -> None:
    assert AStarRoutingStrategy().name == "astar"


def test_astar_route_passthrough_when_no_links() -> None:
    layout = _empty_layout()
    strategy = AStarRoutingStrategy()
    result = strategy.route(layout)
    # no links → no change
    assert result.tree is layout.tree
    assert result.tree.links == []


def test_astar_constructor_defaults() -> None:
    s = AStarRoutingStrategy()
    assert s.cell_size_ratio == 4
    assert s.bend_penalty == 2
    assert s.crossing_penalty == 10
    assert s.max_search_iters == 50_000


def test_astar_constructor_overrides() -> None:
    s = AStarRoutingStrategy(
        cell_size_ratio=2,
        bend_penalty=5,
        crossing_penalty=20,
        max_search_iters=10_000,
    )
    assert s.cell_size_ratio == 2
    assert s.bend_penalty == 5
    assert s.crossing_penalty == 20
    assert s.max_search_iters == 10_000


# ---------------------------------------------------------------------------
# _astar_path — shortest-path tests (Task 3)
# ---------------------------------------------------------------------------

from tests.unit.routing.conftest import make_empty_bitmap, make_walled_bitmap  # noqa: E402


def test_astar_shortest_path_no_obstacles_horizontal() -> None:
    bm = make_empty_bitmap()
    strategy = AStarRoutingStrategy()
    polyline = strategy._astar_path(bm, (1, 1), (10, 1))
    assert polyline is not None
    assert polyline[0] == (1, 1)
    assert polyline[-1] == (10, 1)
    # straight-line: cells == Manhattan distance + 1
    assert len(polyline) == 10  # 9 horizontal steps → 10 cells


def test_astar_shortest_path_no_obstacles_diagonal() -> None:
    bm = make_empty_bitmap()
    strategy = AStarRoutingStrategy()
    polyline = strategy._astar_path(bm, (1, 1), (10, 6))
    assert polyline is not None
    assert polyline[0] == (1, 1)
    assert polyline[-1] == (10, 6)
    # Manhattan distance 9 + 5 = 14 steps → 15 cells
    assert len(polyline) == 15


def test_astar_no_path_returns_none() -> None:
    bm = make_walled_bitmap()
    # target (10, 10) surrounded by 4 obstacles, source far away;
    # but wait — _astar_path always allows the *target* cell itself even
    # if marked. So a "fully surrounded" target is still reachable if
    # ANY of its neighbors are free. The walled fixture marks the 4
    # cardinal neighbors as obstacles, leaving the target cell
    # surrounded by walls AND unreachable from outside.
    strategy = AStarRoutingStrategy(max_search_iters=2000)
    polyline = strategy._astar_path(bm, (1, 1), (10, 10))
    # The 4 cardinal neighbors are walled — A* must abandon and return None
    assert polyline is None


def test_astar_path_endpoints_reachable_when_endpoint_obstacle() -> None:
    """If the TARGET cell itself happens to be an obstacle (e.g. icon
    bbox), the algorithm still allows it as a destination — necessary
    because src and tgt cells of links are at icon CENTERS, which are
    inside the icon bbox marked obstacle in step (1) of routing."""
    bm = make_empty_bitmap()
    bm.mark_obstacle(Geometry(x=40, y=4, width=4, height=4))  # cell (10, 1) marked
    strategy = AStarRoutingStrategy()
    polyline = strategy._astar_path(bm, (1, 1), (10, 1))
    assert polyline is not None
    assert polyline[-1] == (10, 1)
