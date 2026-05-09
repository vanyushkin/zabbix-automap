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
