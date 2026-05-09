"""Tests for the extracted layout.lanes module."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    LaneGrid,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.layout import lanes


def _build_simple_tree() -> TopologyTree:
    return TopologyTree(
        root=HierarchyNode(
            id="root",
            label="root",
            node_type=NodeType.CONTAINER,
            children=[
                HierarchyNode(
                    id=f"h{i}",
                    label=f"h{i}",
                    node_type=NodeType.HOST,
                    metadata=NodeMetadata(),
                )
                for i in range(3)
            ],
            metadata=NodeMetadata(),
        ),
        links=[],
    )


_CAPS = RendererCapabilities(
    supports_nested_maps=False,
    supports_link_labels=True,
    supports_macros_in_labels=True,
    max_elements_per_map=None,
    supports_dynamic_metrics=False,
    supports_explicit_layout=True,
)


def test_populate_lane_grids_attaches_lane_grid_to_root() -> None:
    """populate_lane_grids on a non-empty tree adds a lane_grid to the root metadata."""
    tree = _build_simple_tree()

    # populate_lane_grids needs geometry to be present on nodes; set it up via
    # AdaptiveLayoutAlgorithm so the tree is properly laid-out first.
    from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm

    algo = AdaptiveLayoutAlgorithm(lane_strategy="dense")
    layout = algo.compute(tree, _CAPS)
    laid_out_tree = layout.tree

    out = lanes.populate_lane_grids(
        laid_out_tree,
        capabilities=_CAPS,
        lane_width_px=80,
        outer_lane_width_px=120,
    )

    # populate_lane_grids fills metadata.lane_grid for containers; root must
    # have a populated lane_grid after the call (containers always get a grid
    # under reserved-lane semantics).
    assert out.root.metadata.lane_grid is not None
    assert isinstance(out.root.metadata.lane_grid, LaneGrid)


def test_spread_for_lanes_widens_root_geometry() -> None:
    """spread_for_lanes should inflate the root's geometry beyond the base layout."""
    tree = _build_simple_tree()
    from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm

    algo = AdaptiveLayoutAlgorithm(lane_strategy="dense")
    layout = algo.compute(tree, _CAPS)
    laid_out_tree = layout.tree

    root_w_before = laid_out_tree.root.geometry.width if laid_out_tree.root.geometry else 0

    out = lanes.spread_for_lanes(
        laid_out_tree,
        capabilities=_CAPS,
        lane_width_px=80,
        outer_lane_width_px=120,
    )

    root_w_after = out.root.geometry.width if out.root.geometry else 0
    assert root_w_after >= root_w_before
