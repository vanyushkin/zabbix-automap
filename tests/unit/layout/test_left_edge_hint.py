"""AdaptiveLayoutAlgorithm: left-edge children sit in column 0 of parent."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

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
    )


def _node(
    nid: str,
    *,
    kind: str | None = None,
    hint: str | None = None,
    node_type: NodeType = NodeType.HOST,
) -> HierarchyNode:
    return HierarchyNode(
        id=nid,
        label=nid,
        node_type=node_type,
        metadata=NodeMetadata(kind=kind, geometry_hint=hint),
    )


def test_left_edge_child_sits_left_of_other_children() -> None:
    edge = _node("edge", hint="left-edge", node_type=NodeType.INTERNET)
    h1 = _node("h1")
    h2 = _node("h2")
    parent = HierarchyNode(
        id="city:Moscow",
        label="Moscow",
        node_type=NodeType.CONTAINER,
        children=[h1, h2, edge],
        metadata=NodeMetadata(kind="city"),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[parent],
    )
    AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content").compute(
        TopologyTree(root=root, links=[]), capabilities=_caps()
    )
    assert edge.geometry is not None
    assert h1.geometry is not None
    assert h2.geometry is not None
    assert edge.geometry.x < h1.geometry.x
    assert edge.geometry.x < h2.geometry.x


def test_left_edge_child_with_no_other_regular_children_lays_out() -> None:
    edge = _node("edge", hint="left-edge", node_type=NodeType.INTERNET)
    parent = HierarchyNode(
        id="city:Moscow",
        label="Moscow",
        node_type=NodeType.CONTAINER,
        children=[edge],
        metadata=NodeMetadata(kind="city"),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[parent],
    )
    AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content").compute(
        TopologyTree(root=root, links=[]), capabilities=_caps()
    )
    assert edge.geometry is not None


def test_no_overlap_between_left_edge_and_regular_children() -> None:
    edge = _node("edge", hint="left-edge", node_type=NodeType.INTERNET)
    h1 = _node("h1")
    parent = HierarchyNode(
        id="p",
        label="p",
        node_type=NodeType.CONTAINER,
        children=[h1, edge],
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[parent],
    )
    AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content").compute(
        TopologyTree(root=root, links=[]), capabilities=_caps()
    )
    assert edge.geometry is not None
    assert h1.geometry is not None
    # No overlap — edge ends before h1 starts (or vice versa).
    edge_right = edge.geometry.x + edge.geometry.width
    h1_left = h1.geometry.x
    assert edge_right <= h1_left


@given(
    n_left=st.integers(min_value=1, max_value=3),
    n_regular=st.integers(min_value=1, max_value=5),
)
def test_property_left_edge_x_strictly_less_than_regular_x(n_left: int, n_regular: int) -> None:
    edges = [_node(f"e{i}", hint="left-edge", node_type=NodeType.INTERNET) for i in range(n_left)]
    regs = [_node(f"r{i}") for i in range(n_regular)]
    parent = HierarchyNode(
        id="city",
        label="city",
        node_type=NodeType.CONTAINER,
        children=[*regs, *edges],
        metadata=NodeMetadata(kind="city"),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[parent],
    )
    AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content").compute(
        TopologyTree(root=root, links=[]), capabilities=_caps()
    )
    edge_max_x = max(e.geometry.x for e in edges if e.geometry is not None)
    reg_min_x = min(r.geometry.x for r in regs if r.geometry is not None)
    assert edge_max_x < reg_min_x
