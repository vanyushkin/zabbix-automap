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


# ---------------------------------------------------------------------------
# _build_obstacle_bitmap helpers
# ---------------------------------------------------------------------------


def _two_node_layout() -> LayoutResult:
    """LayoutResult with two HOST leaf nodes, canvas 400x300, icon_size=24."""
    h1 = HierarchyNode(
        id="host:1",
        label="a",
        node_type=NodeType.HOST,
        geometry=Geometry(x=50, y=50, width=24, height=24),
    )
    h2 = HierarchyNode(
        id="host:2",
        label="b",
        node_type=NodeType.HOST,
        geometry=Geometry(x=250, y=150, width=24, height=24),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[h1, h2],
        geometry=Geometry(x=0, y=0, width=400, height=300),
    )
    tree = TopologyTree(root=root, links=[])
    return LayoutResult(
        tree=tree,
        canvas=Geometry(x=0, y=0, width=400, height=300),
        icon_size=24,
        scale=1.0,
    )


def _two_node_layout_with_waypoint() -> LayoutResult:
    """LayoutResult with two HOST leaves plus one WAYPOINT leaf."""
    layout = _two_node_layout()
    wp = HierarchyNode(
        id="wp:1",
        label="",
        node_type=NodeType.WAYPOINT,
        geometry=Geometry(x=150, y=100, width=24, height=24),
        metadata=NodeMetadata(
            kind="waypoint",
            applied_rules=["edge_router"],
            extra={"hosts_label": "false"},
        ),
    )
    layout.tree.root.children.append(wp)
    return layout


def _first_leaf(layout: LayoutResult) -> HierarchyNode:
    """Return the first leaf HOST node found in the tree."""
    for node in _walk(layout.tree.root):
        if node.geometry is not None and not node.children and node.node_type != NodeType.WAYPOINT:
            return node
    raise AssertionError("No leaf host found in layout")


def _waypoint_in(layout: LayoutResult) -> HierarchyNode | None:
    """Return the first WAYPOINT node found in the tree, or None."""
    for node in _walk(layout.tree.root):
        if node.node_type == NodeType.WAYPOINT:
            return node
    return None


# ---------------------------------------------------------------------------
# _build_obstacle_bitmap tests
# ---------------------------------------------------------------------------


def test_build_obstacle_bitmap_marks_icon_bbox() -> None:
    """Leaf icon bbox is marked as obstacle."""
    layout = _two_node_layout()
    strategy = LaneTrackStrategy()
    bm = strategy._build_obstacle_bitmap(layout)
    host = _first_leaf(layout)
    assert host.geometry is not None
    cx = host.geometry.x + host.geometry.width // 2
    cy = host.geometry.y + host.geometry.height // 2
    assert bm.is_obstacle(cx, cy)


def test_build_obstacle_bitmap_marks_dead_zone_below_icon() -> None:
    """Dead zone directly below icon is marked as obstacle."""
    layout = _two_node_layout()
    strategy = LaneTrackStrategy()
    bm = strategy._build_obstacle_bitmap(layout, label_band_px=48)
    host = _first_leaf(layout)
    assert host.geometry is not None
    below_x = host.geometry.x + host.geometry.width // 2
    below_y = host.geometry.y + host.geometry.height + 4  # 4 px below bottom edge
    assert bm.is_obstacle(below_x, below_y)


def test_build_obstacle_bitmap_above_icon_free() -> None:
    """Area above each icon is not marked as obstacle."""
    layout = _two_node_layout()
    strategy = LaneTrackStrategy()
    bm = strategy._build_obstacle_bitmap(layout, label_band_px=48)
    host = _first_leaf(layout)
    assert host.geometry is not None
    above_x = host.geometry.x + host.geometry.width // 2
    above_y = max(0, host.geometry.y - 20)
    assert not bm.is_obstacle(above_x, above_y)


def test_build_obstacle_bitmap_default_band_is_2x_icon_size() -> None:
    """When label_band_px isn't passed, default to icon_size * 2."""
    layout = _two_node_layout()  # icon_size=24
    strategy = LaneTrackStrategy()
    bm_default = strategy._build_obstacle_bitmap(layout)
    bm_explicit = strategy._build_obstacle_bitmap(layout, label_band_px=layout.icon_size * 2)
    host = _first_leaf(layout)
    assert host.geometry is not None
    # point well within the label band (just inside bottom of band)
    well_below_y = host.geometry.y + host.geometry.height + (layout.icon_size * 2) - 1
    assert bm_default.is_obstacle(host.geometry.x + 4, well_below_y) == bm_explicit.is_obstacle(
        host.geometry.x + 4, well_below_y
    )


def test_build_obstacle_bitmap_skips_waypoint_nodes() -> None:
    """Waypoint nodes injected into the tree are NOT marked as obstacles."""
    layout = _two_node_layout_with_waypoint()
    strategy = LaneTrackStrategy()
    bm = strategy._build_obstacle_bitmap(layout)
    waypoint = _waypoint_in(layout)
    assert waypoint is not None
    assert waypoint.geometry is not None
    # The waypoint's position should be free in the bitmap
    assert not bm.is_obstacle(waypoint.geometry.x + 1, waypoint.geometry.y + 1)
