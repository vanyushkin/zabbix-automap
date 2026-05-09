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


def _find(root: HierarchyNode, nid: str) -> HierarchyNode:
    """Find a node by id in the result tree (compute() returns a fresh clone)."""
    if root.id == nid:
        return root
    for c in root.children:
        try:
            return _find(c, nid)
        except KeyError:
            continue
    raise KeyError(nid)


def test_right_edge_node_lays_at_right_of_parent() -> None:
    wan = HierarchyNode(
        id="internet:Moscow:wan",
        label="Internet",
        node_type=NodeType.INTERNET,
        metadata=NodeMetadata(geometry_hint="right-edge"),
    )
    middle = HierarchyNode(id="hyp", label="hyp", node_type=NodeType.HOST)
    tree = _city_with_children(middle, wan)
    result = AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content").compute(tree, _CAPS)

    out_city = result.tree.root.children[0]
    out_wan = _find(result.tree.root, "internet:Moscow:wan")
    out_middle = _find(result.tree.root, "hyp")
    assert out_wan.geometry is not None
    assert out_middle.geometry is not None
    assert out_city.geometry is not None
    wan_right = out_wan.geometry.x + out_wan.geometry.width
    middle_right = out_middle.geometry.x + out_middle.geometry.width
    city_right = out_city.geometry.x + out_city.geometry.width
    assert wan_right > middle_right
    assert wan_right <= city_right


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
    result = AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content").compute(tree, _CAPS)

    out_router = _find(result.tree.root, "host:1")
    out_wan = _find(result.tree.root, "internet:Moscow:wan")
    out_middle = _find(result.tree.root, "hyp")
    assert out_router.geometry is not None
    assert out_wan.geometry is not None
    assert out_middle.geometry is not None
    assert out_middle.geometry.x + out_middle.geometry.width <= out_router.geometry.x
    assert out_router.geometry.x + out_router.geometry.width <= out_wan.geometry.x


def test_right_hint_alone_uses_rightmost_column() -> None:
    router = HierarchyNode(
        id="host:1",
        label="r",
        node_type=NodeType.GATEWAY,
        metadata=NodeMetadata(geometry_hint="right"),
    )
    middle = HierarchyNode(id="hyp", label="hyp", node_type=NodeType.HOST)
    tree = _city_with_children(middle, router)
    result = AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content").compute(tree, _CAPS)

    out_router = _find(result.tree.root, "host:1")
    out_middle = _find(result.tree.root, "hyp")
    assert out_router.geometry is not None
    assert out_middle.geometry is not None
    assert out_router.geometry.x > out_middle.geometry.x
