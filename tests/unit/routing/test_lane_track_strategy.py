from __future__ import annotations

from collections.abc import Iterator

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LabelPlacement,
    LaneGrid,
    LaneSegment,
    LayoutResult,
    NodeMetadata,
    NodeType,
    TopologyLink,
    TopologyTree,
)
from zabbix_automap.routing.lane_track import LaneTrackStrategy


def _make_layout_with_two_hosts() -> LayoutResult:
    h1 = HierarchyNode(
        id="host:1",
        label="a",
        node_type=NodeType.HOST,
        geometry=Geometry(x=10, y=10, width=20, height=20),
    )
    h2 = HierarchyNode(
        id="host:2",
        label="b",
        node_type=NodeType.HOST,
        geometry=Geometry(x=200, y=200, width=20, height=20),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[h1, h2],
        geometry=Geometry(x=0, y=0, width=300, height=300),
        metadata=NodeMetadata(
            lane_grid=LaneGrid(
                rows=(LaneSegment(axis="horizontal", x=0, y=110, length=300, container_id="root"),),
                cols=(LaneSegment(axis="vertical", x=110, y=0, length=300, container_id="root"),),
                outer=(),
            ),
        ),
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
                label_override="",
                applied_rules=["test"],
            )
        ],
    )
    return LayoutResult(
        tree=tree, canvas=Geometry(x=0, y=0, width=300, height=300), icon_size=24, scale=1.0
    )


def _walk(node: HierarchyNode) -> Iterator[HierarchyNode]:
    yield node
    for c in node.children:
        yield from _walk(c)


def test_lanetrack_inserts_at_least_one_waypoint_per_link() -> None:
    layout = _make_layout_with_two_hosts()
    LaneTrackStrategy().route(layout)
    waypoints = [n for n in _walk(layout.tree.root) if n.node_type == NodeType.WAYPOINT]
    assert len(waypoints) >= 1


def test_lanetrack_replaces_logical_link_with_segments() -> None:
    layout = _make_layout_with_two_hosts()
    LaneTrackStrategy().route(layout)
    pairs = {(link.source_id, link.target_id) for link in layout.tree.links}
    assert ("host:1", "host:2") not in pairs
    sources = {link.source_id for link in layout.tree.links}
    assert "host:1" in sources


def test_lanetrack_marks_label_host_for_labeled_link() -> None:
    layout = _make_layout_with_two_hosts()
    LaneTrackStrategy().route(layout)
    waypoints = [n for n in _walk(layout.tree.root) if n.node_type == NodeType.WAYPOINT]
    label_hosts = [w for w in waypoints if w.metadata.extra.get("hosts_label") == "true"]
    assert len(label_hosts) == 1


def test_lanetrack_segments_have_label_placement_none() -> None:
    layout = _make_layout_with_two_hosts()
    LaneTrackStrategy().route(layout)
    for link in layout.tree.links:
        assert link.label_placement == LabelPlacement.NONE


def test_lanetrack_no_op_when_layout_has_no_lanegrid() -> None:
    layout = _make_layout_with_two_hosts()
    layout.tree.root.metadata.lane_grid = None
    before = len(layout.tree.links)
    LaneTrackStrategy().route(layout)
    assert len(layout.tree.links) == before
