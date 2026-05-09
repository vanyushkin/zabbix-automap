from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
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
    supports_dynamic_metrics=True,
    supports_explicit_layout=True,
)


def _city_with_children(*children: HierarchyNode) -> TopologyTree:
    city = HierarchyNode(id="city", label="Moscow", node_type=NodeType.CONTAINER)
    city.children = list(children)
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER)
    root.children = [city]
    return TopologyTree(root=root)


def test_right_edge_node_lays_at_right_of_parent() -> None:
    wan = HierarchyNode(
        id="internet:Moscow:wan",
        label="Internet",
        node_type=NodeType.INTERNET,
        metadata=NodeMetadata(geometry_hint="right-edge"),
    )
    middle = HierarchyNode(id="hyp", label="hyp", node_type=NodeType.HOST)
    tree = _city_with_children(middle, wan)
    AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content").compute(tree, _CAPS)

    city = tree.root.children[0]
    assert wan.geometry is not None
    assert middle.geometry is not None
    assert city.geometry is not None
    assert wan.geometry.x + wan.geometry.width > middle.geometry.x + middle.geometry.width
    assert wan.geometry.x + wan.geometry.width <= city.geometry.x + city.geometry.width


def test_right_node_sits_to_the_left_of_right_edge_node() -> None:
    wan = HierarchyNode(
        id="internet:Moscow:wan",
        label="Internet",
        node_type=NodeType.INTERNET,
        metadata=NodeMetadata(geometry_hint="right-edge"),
    )
    router = HierarchyNode(
        id="host:1",
        label="router-mos-00",
        node_type=NodeType.GATEWAY,
        metadata=NodeMetadata(geometry_hint="right"),
    )
    middle = HierarchyNode(id="hyp", label="hyp", node_type=NodeType.HOST)
    tree = _city_with_children(middle, router, wan)
    AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content").compute(tree, _CAPS)

    assert router.geometry is not None
    assert wan.geometry is not None
    assert middle.geometry is not None
    assert middle.geometry.x + middle.geometry.width <= router.geometry.x
    assert router.geometry.x + router.geometry.width <= wan.geometry.x


def test_right_hint_alone_uses_rightmost_column() -> None:
    router = HierarchyNode(
        id="host:1",
        label="r",
        node_type=NodeType.GATEWAY,
        metadata=NodeMetadata(geometry_hint="right"),
    )
    middle = HierarchyNode(id="hyp", label="hyp", node_type=NodeType.HOST)
    tree = _city_with_children(middle, router)
    AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content").compute(tree, _CAPS)

    assert router.geometry is not None
    assert middle.geometry is not None
    assert router.geometry.x > middle.geometry.x
