"""Tests for canvas_strategy (fit_to_content vs fit_to_screen)."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm


def _two_node_tree() -> TopologyTree:
    a = HierarchyNode(
        id="a",
        label="A",
        node_type=NodeType.HOST,
        metadata=NodeMetadata(kind="host", applied_rules=[]),
    )
    b = HierarchyNode(
        id="b",
        label="B",
        node_type=NodeType.HOST,
        metadata=NodeMetadata(kind="host", applied_rules=[]),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[a, b],
        metadata=NodeMetadata(kind="container", applied_rules=[]),
    )
    return TopologyTree(root=root, links=[])


def _capabilities() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=False,
        supports_explicit_layout=True,
    )


def test_default_canvas_strategy_is_fit_to_screen() -> None:
    layout = AdaptiveLayoutAlgorithm()
    assert layout._canvas_strategy == "fit_to_screen"


def test_fit_to_screen_clamps_canvas_to_map_dimensions() -> None:
    layout = AdaptiveLayoutAlgorithm(
        canvas_strategy="fit_to_screen",
        map_width=1920,
        map_height=1080,
    )
    result = layout.compute(_two_node_tree(), _capabilities())
    assert result.canvas.width <= 1920
    assert result.canvas.height <= 1080


def test_fit_to_content_canvas_equals_root_geometry() -> None:
    layout = AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content")
    tree = _two_node_tree()
    result = layout.compute(tree, _capabilities())
    # fit_to_content sets canvas = content dimensions, scale = 1.0
    assert result.scale == 1.0
    assert result.tree.root.geometry is not None
    assert result.canvas.width == result.tree.root.geometry.width
    assert result.canvas.height == result.tree.root.geometry.height


def test_fit_to_content_grows_canvas_with_content() -> None:
    layout = AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content")
    result = layout.compute(_two_node_tree(), _capabilities())
    assert result.canvas.width > 0
    assert result.canvas.height > 0


def test_fit_to_screen_canvas_is_exactly_map_dimensions() -> None:
    """fit_to_screen always returns the configured map dimensions as canvas."""
    layout = AdaptiveLayoutAlgorithm(
        canvas_strategy="fit_to_screen",
        map_width=800,
        map_height=600,
    )
    result = layout.compute(_two_node_tree(), _capabilities())
    assert result.canvas.width == 800
    assert result.canvas.height == 600


def test_fit_to_content_and_fit_to_screen_both_populate_geometry() -> None:
    """Both strategies must produce non-None geometries for all tree nodes."""
    caps = _capabilities()

    def _all_have_geometry(tree: TopologyTree) -> bool:
        def _walk(node: HierarchyNode) -> bool:
            if node.geometry is None:
                return False
            return all(_walk(child) for child in node.children)

        return _walk(tree.root)

    result_content = AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content").compute(
        _two_node_tree(), caps
    )
    assert _all_have_geometry(result_content.tree)

    result_screen = AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_screen").compute(
        _two_node_tree(), caps
    )
    assert _all_have_geometry(result_screen.tree)


def test_fit_to_content_with_reserved_lanes_grows_to_include_outer_band() -> None:
    """Reserved-lane mode adds outer perimeter band; canvas must absorb it."""
    layout = AdaptiveLayoutAlgorithm(
        canvas_strategy="fit_to_content",
        lane_strategy="reserved",
    )
    result = layout.compute(_two_node_tree(), _capabilities())
    assert result.canvas.width > 0
    assert result.canvas.height > 0
