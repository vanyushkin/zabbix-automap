# tests/unit/layout/test_container_label_sizing.py
"""F-1 reproducer: container header label must factor into container width."""
from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=False,
        supports_explicit_layout=True,
        font_char_px=8,
        label_below_icon_px=40,
    )


def test_long_container_label_widens_container() -> None:
    """A container with a single small host but a long header label must
    still be at least as wide as the label that will sit on top of it.

    Without this fix, the header label visually overflows the container
    rectangle, and any aspect-ratio scorer based on canvas dims is
    consistently smaller than what the user actually sees rendered."""
    long_label = "Big_City_With_A_Long_Compound_Name_2"
    host = HierarchyNode(
        id="host-1",
        label="h1",
        node_type=NodeType.HOST,
        children=(),
        metadata=NodeMetadata(),
    )
    container = HierarchyNode(
        id="city-1",
        label=long_label,
        node_type=NodeType.CONTAINER,
        children=(host,),
        metadata=NodeMetadata(),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=(container,),
        metadata=NodeMetadata(),
    )
    tree = TopologyTree(root=root, links=())
    caps = _caps()

    layout = AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content")
    result = layout.compute(tree, capabilities=caps)

    expected_min_w = len(long_label) * caps.font_char_px
    container_geom = result.tree.root.children[0].geometry
    assert container_geom is not None
    assert container_geom.width >= expected_min_w, (
        f"Container width {container_geom.width} smaller than its header "
        f"label width {expected_min_w} — header will overflow."
    )
