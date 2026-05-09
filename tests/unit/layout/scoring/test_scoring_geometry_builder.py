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
