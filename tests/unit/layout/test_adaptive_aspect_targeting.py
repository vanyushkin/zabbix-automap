"""Phase L1: adaptive root-cols selection by canvas aspect."""

from __future__ import annotations

from zabbix_automap.contracts.render import RendererCapabilities
from zabbix_automap.contracts.topology import HierarchyNode, NodeMetadata, NodeType, TopologyTree
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm


def _stub_caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=False,
        supports_explicit_layout=True,
    )


def _wide_tree() -> TopologyTree:
    """Build a simple tree with 8 leaf children of root — supports 1, 2, 4, 8 cols."""
    children = [
        HierarchyNode(
            id=f"h{i}",
            label=f"h{i}",
            node_type=NodeType.HOST,
            metadata=NodeMetadata(),
        )
        for i in range(8)
    ]
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=children,
        metadata=NodeMetadata(),
    )
    return TopologyTree(root=root, links=[])


def test_wide_canvas_picks_wider_layout_aspect() -> None:
    """Ultra-wide canvas (3:1) should produce a layout closer to 3:1 than 1:1."""
    tree = _wide_tree()
    layout = AdaptiveLayoutAlgorithm(
        canvas_strategy="fit_to_screen", map_width=3000, map_height=1000
    )
    result = layout.compute(tree, _stub_caps())
    root_geom = result.tree.root.geometry
    assert root_geom is not None
    layout_aspect = root_geom.width / root_geom.height
    assert layout_aspect > 1.5, (
        f"wide canvas should produce wide layout, got aspect {layout_aspect}"
    )


def test_tall_canvas_picks_taller_layout_aspect() -> None:
    """Tall canvas (1:3) should produce a layout closer to 1:3."""
    tree = _wide_tree()
    layout = AdaptiveLayoutAlgorithm(
        canvas_strategy="fit_to_screen", map_width=1000, map_height=3000
    )
    result = layout.compute(tree, _stub_caps())
    root_geom = result.tree.root.geometry
    assert root_geom is not None
    layout_aspect = root_geom.width / root_geom.height
    assert layout_aspect < 1.0, (
        f"tall canvas should produce tall layout, got aspect {layout_aspect}"
    )


def test_square_canvas_picks_square_layout_aspect() -> None:
    """Square canvas (1:1) should produce a layout close to 1:1."""
    tree = _wide_tree()
    layout = AdaptiveLayoutAlgorithm(
        canvas_strategy="fit_to_screen", map_width=2000, map_height=2000
    )
    result = layout.compute(tree, _stub_caps())
    root_geom = result.tree.root.geometry
    assert root_geom is not None
    layout_aspect = root_geom.width / root_geom.height
    assert 0.5 < layout_aspect < 2.0, (
        f"square canvas should produce squarish layout, got {layout_aspect}"
    )


def test_layout_still_fits_when_aspect_targeted() -> None:
    """Ensure aspect targeting doesn't violate fit invariant."""
    tree = _wide_tree()
    for w, h in [(2000, 1000), (1000, 2000), (3000, 800)]:
        layout = AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_screen", map_width=w, map_height=h)
        result = layout.compute(tree, _stub_caps())
        root_geom = result.tree.root.geometry
        assert root_geom is not None
        assert result.scale * root_geom.width <= w + 1, "scaled width exceeds canvas"
        assert result.scale * root_geom.height <= h + 1, "scaled height exceeds canvas"
