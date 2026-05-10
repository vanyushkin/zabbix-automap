"""LinkClass + classify_link semantics."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    TopologyLink,
    TopologyTree,
)
from zabbix_automap.contracts.layout import Geometry, LayoutResult
from zabbix_automap.routing._classify import LinkClass, classify_link


def _layout_with_two_hosts(x1: int, x2: int, parent_id: str = "root") -> LayoutResult:
    parent_children = [
        HierarchyNode(
            id="h1",
            label="h1",
            node_type=NodeType.HOST,
            children=[],
            metadata=NodeMetadata(),
            geometry=Geometry(x=x1, y=0, width=64, height=64),
        ),
        HierarchyNode(
            id="h2",
            label="h2",
            node_type=NodeType.HOST,
            children=[],
            metadata=NodeMetadata(),
            geometry=Geometry(x=x2, y=0, width=64, height=64),
        ),
    ]
    if parent_id == "root":
        root = HierarchyNode(
            id="root",
            label="",
            node_type=NodeType.CONTAINER,
            children=parent_children,
            metadata=NodeMetadata(),
        )
    else:
        sub_container = HierarchyNode(
            id=parent_id,
            label=parent_id,
            node_type=NodeType.CONTAINER,
            children=parent_children,
            metadata=NodeMetadata(),
        )
        root = HierarchyNode(
            id="root",
            label="",
            node_type=NodeType.CONTAINER,
            children=[sub_container],
            metadata=NodeMetadata(),
        )
    return LayoutResult(
        tree=TopologyTree(root=root, links=[]),
        canvas=Geometry(x=0, y=0, width=2000, height=1000),
        icon_size=64,
        scale=1.0,
    )


def _link() -> TopologyLink:
    return TopologyLink(
        source_id="h1",
        target_id="h2",
        lca_node_id="root",
        in_metric=None,
        out_metric=None,
    )


def test_classify_short_local_within_same_container() -> None:
    layout = _layout_with_two_hosts(x1=0, x2=100)  # 100 px Manhattan
    assert classify_link(_link(), layout) == LinkClass.SHORT_LOCAL


def test_classify_long_distance() -> None:
    layout = _layout_with_two_hosts(x1=0, x2=500)  # > 200 px
    assert classify_link(_link(), layout) == LinkClass.LONG_CROSS_CONTAINER


def test_classify_at_boundary_200px() -> None:
    """Manhattan distance == 200 stays SHORT_LOCAL (inclusive boundary)."""
    layout = _layout_with_two_hosts(x1=0, x2=200)
    # Centers: 32 and 232 → 200 distance
    assert classify_link(_link(), layout) == LinkClass.SHORT_LOCAL


def test_classify_cross_container_short_distance() -> None:
    """Even short links classify as LONG_CROSS_CONTAINER if they cross containers."""
    h1 = HierarchyNode(
        id="h1",
        label="h1",
        node_type=NodeType.HOST,
        children=[],
        metadata=NodeMetadata(),
        geometry=Geometry(x=0, y=0, width=64, height=64),
    )
    h2 = HierarchyNode(
        id="h2",
        label="h2",
        node_type=NodeType.HOST,
        children=[],
        metadata=NodeMetadata(),
        geometry=Geometry(x=100, y=0, width=64, height=64),
    )
    city = HierarchyNode(
        id="city",
        label="city",
        node_type=NodeType.CONTAINER,
        children=[h2],
        metadata=NodeMetadata(),
    )
    root = HierarchyNode(
        id="root",
        label="",
        node_type=NodeType.CONTAINER,
        children=[h1, city],
        metadata=NodeMetadata(),
    )
    layout_x = LayoutResult(
        tree=TopologyTree(root=root, links=[]),
        canvas=Geometry(x=0, y=0, width=2000, height=1000),
        icon_size=64,
        scale=1.0,
    )
    assert classify_link(_link(), layout_x) == LinkClass.LONG_CROSS_CONTAINER


def test_classify_missing_geometry_falls_back_to_long_cross() -> None:
    """Defensive: if either endpoint lacks geometry, treat as long/cross (router-of-last-resort)."""
    layout = _layout_with_two_hosts(x1=0, x2=100)
    # Replace h1 with a no-geometry copy
    layout.tree.root.children[0] = HierarchyNode(
        id="h1",
        label="h1",
        node_type=NodeType.HOST,
        children=[],
        metadata=NodeMetadata(),
        geometry=None,
    )
    assert classify_link(_link(), layout) == LinkClass.LONG_CROSS_CONTAINER
