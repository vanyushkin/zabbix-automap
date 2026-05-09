"""AdaptiveLayoutAlgorithm: left-edge children sit in column 0 of parent."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from zabbix_automap.contracts import (
    GeometryHint,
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
    hint: GeometryHint | None = None,
    node_type: NodeType = NodeType.HOST,
) -> HierarchyNode:
    return HierarchyNode(
        id=nid,
        label=nid,
        node_type=node_type,
        metadata=NodeMetadata(kind=kind, geometry_hint=hint),
    )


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
    result = AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content").compute(
        TopologyTree(root=root, links=[]), capabilities=_caps()
    )
    out_edge = _find(result.tree.root, "edge")
    out_h1 = _find(result.tree.root, "h1")
    out_h2 = _find(result.tree.root, "h2")
    assert out_edge.geometry is not None
    assert out_h1.geometry is not None
    assert out_h2.geometry is not None
    assert out_edge.geometry.x < out_h1.geometry.x
    assert out_edge.geometry.x < out_h2.geometry.x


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
    result = AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content").compute(
        TopologyTree(root=root, links=[]), capabilities=_caps()
    )
    out_edge = _find(result.tree.root, "edge")
    assert out_edge.geometry is not None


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
    result = AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content").compute(
        TopologyTree(root=root, links=[]), capabilities=_caps()
    )
    out_edge = _find(result.tree.root, "edge")
    out_h1 = _find(result.tree.root, "h1")
    assert out_edge.geometry is not None
    assert out_h1.geometry is not None
    # No overlap — edge ends before h1 starts (or vice versa).
    edge_right = out_edge.geometry.x + out_edge.geometry.width
    h1_left = out_h1.geometry.x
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
    result = AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content").compute(
        TopologyTree(root=root, links=[]), capabilities=_caps()
    )
    out_edges = [_find(result.tree.root, e.id) for e in edges]
    out_regs = [_find(result.tree.root, r.id) for r in regs]
    edge_max_x = max(e.geometry.x for e in out_edges if e.geometry is not None)
    reg_min_x = min(r.geometry.x for r in out_regs if r.geometry is not None)
    assert edge_max_x < reg_min_x
