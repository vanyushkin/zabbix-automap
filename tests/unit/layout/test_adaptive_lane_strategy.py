from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    LaneGrid,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm

_CAPS = RendererCapabilities(
    supports_nested_maps=False,
    supports_link_labels=True,
    supports_macros_in_labels=True,
    max_elements_per_map=None,
    supports_dynamic_metrics=False,
    supports_explicit_layout=True,
)


def _simple_tree() -> TopologyTree:
    """Root → 2 host children. Two columns, one column-gap to reserve."""
    h1 = HierarchyNode(id="host:1", label="a", node_type=NodeType.HOST)
    h2 = HierarchyNode(id="host:2", label="b", node_type=NodeType.HOST)
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[h1, h2])
    return TopologyTree(root=root)


def test_dense_strategy_does_not_write_lanes() -> None:
    algo = AdaptiveLayoutAlgorithm(lane_strategy="dense")
    tree = _simple_tree()
    algo.compute(tree, _CAPS)
    assert "lanes_present" not in tree.root.metadata.extra


def test_reserved_strategy_writes_lanes_present_marker() -> None:
    algo = AdaptiveLayoutAlgorithm(lane_strategy="reserved")
    tree = _simple_tree()
    result = algo.compute(tree, _CAPS)
    assert result.tree.root.metadata.extra.get("lanes_present") == "true"


def test_reserved_strategy_lane_grid_attribute_is_lanegrid_instance() -> None:
    algo = AdaptiveLayoutAlgorithm(lane_strategy="reserved")
    tree = _simple_tree()
    result = algo.compute(tree, _CAPS)
    assert isinstance(result.tree.root.metadata.lane_grid, LaneGrid)


def test_reserved_strategy_widens_canvas_vs_dense() -> None:
    """`reserved` must add gap between siblings → wider canvas than dense."""
    dense = AdaptiveLayoutAlgorithm(lane_strategy="dense")
    reserved = AdaptiveLayoutAlgorithm(lane_strategy="reserved")
    t1 = _simple_tree()
    t2 = _simple_tree()
    r1 = dense.compute(t1, _CAPS)
    r2 = reserved.compute(t2, _CAPS)
    assert r2.canvas.width > r1.canvas.width


def test_reserved_grid_has_at_least_one_col_lane_for_two_columns() -> None:
    algo = AdaptiveLayoutAlgorithm(lane_strategy="reserved")
    tree = _simple_tree()
    result = algo.compute(tree, _CAPS)
    grid = result.tree.root.metadata.lane_grid
    assert grid is not None
    assert len(grid.cols) >= 1
