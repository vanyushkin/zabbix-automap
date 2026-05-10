from __future__ import annotations

import logging
from collections.abc import Iterator

import pytest

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LabelPlacement,
    LayoutResult,
    NodeType,
    TopologyLink,
    TopologyTree,
)
from zabbix_automap.routing.gap_fill import GapFillStrategy


def _layout_two_hosts_with_gap() -> LayoutResult:
    """Two hosts at (10,100) and (300,100), wide gap between them."""
    h1 = HierarchyNode(
        id="host:1",
        label="a",
        node_type=NodeType.HOST,
        geometry=Geometry(x=10, y=100, width=24, height=24),
    )
    h2 = HierarchyNode(
        id="host:2",
        label="b",
        node_type=NodeType.HOST,
        geometry=Geometry(x=300, y=100, width=24, height=24),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[h1, h2],
        geometry=Geometry(x=0, y=0, width=400, height=300),
    )
    tree = TopologyTree(
        root=root,
        links=[
            TopologyLink(
                source_id="host:1",
                target_id="host:2",
                lca_node_id="root",
                in_metric=None,
                out_metric=None,
                label_placement=LabelPlacement.LINK_LINE,
                label_override="vpn-ip-10.0.0.1",
                applied_rules=["test"],
            )
        ],
    )
    return LayoutResult(
        tree=tree, canvas=Geometry(x=0, y=0, width=400, height=300), icon_size=24, scale=1.0
    )


def _walk(node: HierarchyNode) -> Iterator[HierarchyNode]:
    yield node
    for c in node.children:
        yield from _walk(c)


def test_gapfill_inserts_one_waypoint_in_free_midpoint() -> None:
    layout = _layout_two_hosts_with_gap()
    GapFillStrategy().route(layout)
    waypoints = [n for n in _walk(layout.tree.root) if n.node_type == NodeType.WAYPOINT]
    assert len(waypoints) == 1


def test_gapfill_replaces_link_with_two_segments() -> None:
    layout = _layout_two_hosts_with_gap()
    GapFillStrategy().route(layout)
    pairs = {(link.source_id, link.target_id) for link in layout.tree.links}
    assert ("host:1", "host:2") not in pairs
    assert sum(1 for link in layout.tree.links if link.source_id == "host:1") == 1
    assert sum(1 for link in layout.tree.links if link.target_id == "host:2") == 1


def test_gapfill_label_host_carries_label_override() -> None:
    layout = _layout_two_hosts_with_gap()
    GapFillStrategy().route(layout)
    [waypoint] = [n for n in _walk(layout.tree.root) if n.node_type == NodeType.WAYPOINT]
    assert waypoint.metadata.extra["hosts_label"] == "true"
    assert waypoint.metadata.extra.get("label_text") == "vpn-ip-10.0.0.1"


def test_gapfill_unlabeled_link_is_left_alone() -> None:
    layout = _layout_two_hosts_with_gap()
    layout.tree.links[0] = TopologyLink(
        source_id="host:1",
        target_id="host:2",
        lca_node_id="root",
        in_metric=None,
        out_metric=None,
        label_placement=LabelPlacement.NONE,
        label_override="",
        applied_rules=[],
    )
    GapFillStrategy().route(layout)
    waypoints = [n for n in _walk(layout.tree.root) if n.node_type == NodeType.WAYPOINT]
    assert waypoints == []
    assert any(
        link.source_id == "host:1" and link.target_id == "host:2" for link in layout.tree.links
    )


def test_gap_fill_uses_fallback_waypoint_when_no_free_slot(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """J1: When the bitmap can't find a free area, GapFill must insert a
    perpendicular-offset fallback waypoint and emit a warning.  The original
    link is replaced with two segments threading through the waypoint."""
    h1 = HierarchyNode(
        id="host:1",
        label="a",
        node_type=NodeType.HOST,
        geometry=Geometry(x=0, y=0, width=100, height=100),
    )
    h2 = HierarchyNode(
        id="host:2",
        label="b",
        node_type=NodeType.HOST,
        geometry=Geometry(x=100, y=100, width=100, height=100),
    )
    blocker = HierarchyNode(
        id="blk",
        label="x",
        node_type=NodeType.HOST,
        geometry=Geometry(x=50, y=50, width=100, height=100),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[h1, h2, blocker],
        geometry=Geometry(x=0, y=0, width=200, height=200),
    )
    tree = TopologyTree(
        root=root,
        links=[
            TopologyLink(
                source_id="host:1",
                target_id="host:2",
                lca_node_id="root",
                in_metric=None,
                out_metric=None,
                label_placement=LabelPlacement.LINK_LINE,
                label_override="x",
                applied_rules=[],
            ),
        ],
    )
    layout = LayoutResult(
        tree=tree, canvas=Geometry(x=0, y=0, width=200, height=200), icon_size=24, scale=1.0
    )
    with caplog.at_level(logging.WARNING, logger="zabbix_automap.routing.gap_fill"):
        out = GapFillStrategy().route(layout)

    # J1: link is split into two segments via a fallback waypoint.
    assert len(out.tree.links) == 2
    wp_id = "wp:host:1:host:2"
    assert any(lnk.source_id == "host:1" and lnk.target_id == wp_id for lnk in out.tree.links)
    assert any(lnk.source_id == wp_id and lnk.target_id == "host:2" for lnk in out.tree.links)

    # Fallback waypoint is inserted.
    waypoint_count = sum(1 for c in out.tree.root.children if c.node_type == NodeType.WAYPOINT)
    assert waypoint_count == 1, "fallback waypoint must be inserted even when bitmap is full"

    # Warning must mention the link endpoints and the word "fallback".
    assert any(
        "host:1" in rec.message and "host:2" in rec.message and "fallback" in rec.message
        for rec in caplog.records
    )
