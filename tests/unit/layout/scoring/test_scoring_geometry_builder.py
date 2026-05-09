"""Tests for ScoringGeometryBuilder — LayoutResult → ScoringGeometry."""

from __future__ import annotations

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LayoutResult,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder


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
        container_label_px=24,
    )


def test_builder_extracts_host_and_container_labels() -> None:
    host = HierarchyNode(
        id="h1",
        label="server-01",
        node_type=NodeType.HOST,
        children=[],
        metadata=NodeMetadata(),
        geometry=Geometry(x=10, y=10, width=48, height=48),
    )
    container = HierarchyNode(
        id="city-1",
        label="Moscow",
        node_type=NodeType.CONTAINER,
        children=[host],
        metadata=NodeMetadata(),
        geometry=Geometry(x=0, y=0, width=200, height=150),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[container],
        metadata=NodeMetadata(),
        geometry=Geometry(x=0, y=0, width=200, height=150),
    )
    tree = TopologyTree(root=root, links=[])
    layout = LayoutResult(
        tree=tree,
        canvas=Geometry(0, 0, 200, 150),
        icon_size=48,
        scale=1.0,
    )

    sg = ScoringGeometryBuilder(_caps()).build(layout)

    assert sg.canvas_width == 200
    assert sg.canvas_height == 150
    assert len(sg.icon_rects) == 1
    assert any(lb.kind == "host_label" and lb.owner_id == "h1" for lb in sg.label_rects)
    assert any(lb.kind == "container_label" and lb.owner_id == "city-1" for lb in sg.label_rects)


def test_builder_follows_routed_waypoints() -> None:
    """When EdgeRouter has inserted waypoint nodes, polylines must trace
    the full routed segment chain, not the straight src->tgt line."""
    from zabbix_automap.contracts import TopologyLink

    h1 = HierarchyNode(
        id="h1",
        label="h1",
        node_type=NodeType.HOST,
        children=[],
        metadata=NodeMetadata(),
        geometry=Geometry(x=0, y=0, width=10, height=10),
    )
    wp = HierarchyNode(
        id="wp1",
        label="",
        node_type=NodeType.WAYPOINT,
        children=[],
        metadata=NodeMetadata(),
        geometry=Geometry(x=50, y=100, width=1, height=1),
    )
    h2 = HierarchyNode(
        id="h2",
        label="h2",
        node_type=NodeType.HOST,
        children=[],
        metadata=NodeMetadata(),
        geometry=Geometry(x=100, y=200, width=10, height=10),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[h1, wp, h2],
        metadata=NodeMetadata(),
        geometry=Geometry(0, 0, 110, 210),
    )
    # Routed link: h1 -> wp1 -> h2 (two segments)
    seg1 = TopologyLink(
        source_id="h1",
        target_id="wp1",
        lca_node_id="root",
        in_metric=None,
        out_metric=None,
    )
    seg2 = TopologyLink(
        source_id="wp1",
        target_id="h2",
        lca_node_id="root",
        in_metric=None,
        out_metric=None,
    )
    tree = TopologyTree(root=root, links=[seg1, seg2])
    layout = LayoutResult(
        tree=tree,
        canvas=Geometry(0, 0, 110, 210),
        icon_size=10,
        scale=1.0,
    )

    sg = ScoringGeometryBuilder(_caps()).build(layout)
    # Two distinct polylines (one per segment) is fine; the scorer treats
    # them pairwise. The key invariant is that the wp1 coordinate (50,100)
    # appears as an endpoint somewhere.
    flat_points = {p for poly in sg.polylines for p in poly}
    assert (50, 100) in flat_points, (
        "Waypoint coordinate not found in any polyline - builder is "
        "ignoring routed segments and emitting only direct src->tgt lines."
    )
