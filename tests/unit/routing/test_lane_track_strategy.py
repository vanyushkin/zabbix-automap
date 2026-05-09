from __future__ import annotations

import logging
from collections.abc import Iterator

import pytest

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


def test_lane_track_raises_when_lane_grid_missing() -> None:
    """LaneTrack on a layout without lane_grid must raise RoutingPreconditionError."""
    from zabbix_automap.routing.base import RoutingPreconditionError

    root = HierarchyNode(
        id="root",
        label="",
        node_type=NodeType.CONTAINER,
        children=[],
        metadata=NodeMetadata(lane_grid=None),
    )
    layout = LayoutResult(
        tree=TopologyTree(root=root, links=[]),
        canvas=Geometry(x=0, y=0, width=100, height=100),
        icon_size=24,
        scale=1.0,
    )

    with pytest.raises(RoutingPreconditionError, match="lane_grid"):
        LaneTrackStrategy().route(layout)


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


# ---------------------------------------------------------------------------
# Free-slot search + cross-link conflict resolution helpers
# ---------------------------------------------------------------------------


def _layout_with_lane_grid_and_two_hosts_far_apart() -> LayoutResult:
    """Two hosts placed far apart (x=68 and x=308) with a row lane at y=200.

    The midpoint between the hosts is at x=188, well away from either host
    center, so _find_free_label_slot should prefer a slot near the midpoint
    rather than falling back to src_cx=80.
    """
    # h1 at x=56..80 (cx=68), h2 at x=296..320 (cx=308)
    h1 = HierarchyNode(
        id="host:A",
        label="A",
        node_type=NodeType.HOST,
        geometry=Geometry(x=56, y=180, width=24, height=24),
    )
    h2 = HierarchyNode(
        id="host:B",
        label="B",
        node_type=NodeType.HOST,
        geometry=Geometry(x=296, y=180, width=24, height=24),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[h1, h2],
        geometry=Geometry(x=0, y=0, width=400, height=400),
        metadata=NodeMetadata(
            lane_grid=LaneGrid(
                rows=(LaneSegment(axis="horizontal", x=0, y=200, length=400, container_id="root"),),
                cols=(),
                outer=(),
            ),
        ),
    )
    tree = TopologyTree(
        root=root,
        links=[
            TopologyLink(
                source_id="host:A",
                target_id="host:B",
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
        tree=tree,
        canvas=Geometry(x=0, y=0, width=400, height=400),
        icon_size=24,
        scale=1.0,
    )


def _layout_with_obstacle_blocking_entire_row_lane() -> LayoutResult:
    """Layout where obstacles are packed densely along the row lane y=150,
    leaving no space for a 96×56 label rect between x=68 (src_cx) and x=308
    (tgt_cx). Achieved by filling every cell row in a large Geometry.
    """
    # Two hosts close together so that [x_min, x_max] = [68, 308] but the
    # midpoint region is blocked by a thick obstacle strip covering y=122..178
    # (fully overlapping the label_h=56 window centered at y=150).
    h1 = HierarchyNode(
        id="host:C",
        label="C",
        node_type=NodeType.HOST,
        geometry=Geometry(x=56, y=130, width=24, height=24),
    )
    h2 = HierarchyNode(
        id="host:D",
        label="D",
        node_type=NodeType.HOST,
        geometry=Geometry(x=296, y=130, width=24, height=24),
    )
    # A giant blocker host in the middle that fully occupies the row-lane band
    blocker = HierarchyNode(
        id="host:blocker",
        label="blocker",
        node_type=NodeType.HOST,
        geometry=Geometry(x=56, y=100, width=260, height=150),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[h1, h2, blocker],
        geometry=Geometry(x=0, y=0, width=400, height=400),
        metadata=NodeMetadata(
            lane_grid=LaneGrid(
                rows=(LaneSegment(axis="horizontal", x=0, y=150, length=400, container_id="root"),),
                cols=(),
                outer=(),
            ),
        ),
    )
    tree = TopologyTree(
        root=root,
        links=[
            TopologyLink(
                source_id="host:C",
                target_id="host:D",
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
        tree=tree,
        canvas=Geometry(x=0, y=0, width=400, height=400),
        icon_size=24,
        scale=1.0,
    )


def _layout_with_two_links_sharing_row() -> LayoutResult:
    """Three hosts on a shared row lane at y=200. Two labeled links share this
    lane, so the second waypoint must avoid the dead zone of the first.

    h1(cx=68)  h2(cx=200)  h3(cx=332)
    link1: h1→h3  (midpoint ~200)
    link2: h1→h2  (midpoint ~134)

    After link1 places its waypoint near x=200, link2 must land somewhere
    other than x=200 to avoid the obstacle.
    """
    h1 = HierarchyNode(
        id="host:E",
        label="E",
        node_type=NodeType.HOST,
        geometry=Geometry(x=56, y=180, width=24, height=24),
    )
    h2 = HierarchyNode(
        id="host:F",
        label="F",
        node_type=NodeType.HOST,
        geometry=Geometry(x=188, y=180, width=24, height=24),
    )
    h3 = HierarchyNode(
        id="host:G",
        label="G",
        node_type=NodeType.HOST,
        geometry=Geometry(x=320, y=180, width=24, height=24),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[h1, h2, h3],
        geometry=Geometry(x=0, y=0, width=500, height=400),
        metadata=NodeMetadata(
            lane_grid=LaneGrid(
                rows=(LaneSegment(axis="horizontal", x=0, y=200, length=500, container_id="root"),),
                cols=(),
                outer=(),
            ),
        ),
    )
    tree = TopologyTree(
        root=root,
        links=[
            TopologyLink(
                source_id="host:E",
                target_id="host:G",
                lca_node_id="root",
                in_metric=None,
                out_metric=None,
                label_placement=LabelPlacement.LINK_LINE,
                label_override="",
                applied_rules=["test"],
            ),
            TopologyLink(
                source_id="host:E",
                target_id="host:F",
                lca_node_id="root",
                in_metric=None,
                out_metric=None,
                label_placement=LabelPlacement.LINK_LINE,
                label_override="",
                applied_rules=["test"],
            ),
        ],
    )
    return LayoutResult(
        tree=tree,
        canvas=Geometry(x=0, y=0, width=500, height=400),
        icon_size=24,
        scale=1.0,
    )


# ---------------------------------------------------------------------------
# Free-slot search tests
# ---------------------------------------------------------------------------


def test_route_places_label_in_free_slot_when_available() -> None:
    """When the row-lane between src/tgt has a free area, label-host waypoint
    should land there instead of at src_cx."""
    layout = _layout_with_lane_grid_and_two_hosts_far_apart()
    strategy = LaneTrackStrategy()
    result = strategy.route(layout)
    waypoints = [n for n in _walk(result.tree.root) if n.node_type == NodeType.WAYPOINT]
    label_wp = next(
        (wp for wp in waypoints if wp.metadata.extra.get("hosts_label") == "true"), None
    )
    assert label_wp is not None
    assert label_wp.geometry is not None
    # src center x = 56 + 24//2 = 68; with free-slot search midpoint ~188
    # should be preferred over 68 when space exists
    src_cx = 68
    wp_cx = label_wp.geometry.x + label_wp.geometry.width // 2
    assert wp_cx != src_cx, (
        f"Expected waypoint NOT at src_cx={src_cx}, got {wp_cx}. "
        "Free-slot search should have placed it near midpoint."
    )


def test_lane_track_skips_link_when_no_free_slot(caplog: pytest.LogCaptureFixture) -> None:
    """When no free slot exists on the row lane, LaneTrack must leave the
    link unchanged (no degraded waypoint at src_cx)."""
    layout = _layout_with_obstacle_blocking_entire_row_lane()
    strategy = LaneTrackStrategy()
    with caplog.at_level(logging.WARNING, logger="zabbix_automap.routing.lane_track"):
        out = strategy.route(layout)

    waypoint_count = sum(1 for c in out.tree.root.children if c.node_type == NodeType.WAYPOINT)
    assert waypoint_count == 0, "no degraded waypoint must be inserted on fallback"
    assert len(out.tree.links) == 1
    assert out.tree.links[0].source_id == "host:C"
    assert out.tree.links[0].target_id == "host:D"
    assert any("no free label slot" in rec.message for rec in caplog.records)


def test_route_marks_placed_waypoint_as_obstacle(caplog: pytest.LogCaptureFixture) -> None:
    """After placing a labeled waypoint, subsequent links in the same row that
    have no remaining free slot must be skipped (not stacked at an arbitrary x).

    The layout has two links sharing a short row lane:
      link1 (host:E→host:G) — wide span, gets a free slot near midpoint.
      link2 (host:E→host:F) — narrower span; after link1's dead zone is
        registered, no free slot remains, so link2 passes through untouched.
    """
    layout = _layout_with_two_links_sharing_row()
    strategy = LaneTrackStrategy()
    with caplog.at_level(logging.WARNING, logger="zabbix_automap.routing.lane_track"):
        result = strategy.route(layout)
    waypoints = [n for n in _walk(result.tree.root) if n.node_type == NodeType.WAYPOINT]
    label_wps = [wp for wp in waypoints if wp.metadata.extra.get("hosts_label") == "true"]
    # link1 succeeds; link2 is skipped via fallback — exactly 1 label waypoint placed
    assert len(label_wps) == 1, (
        "only the first link (wide span) should have a label waypoint; "
        "the second link must be skipped when no free slot remains"
    )
    # The skipped link must still appear in tree.links (straight-line passthrough)
    link_pairs = {(lk.source_id, lk.target_id) for lk in result.tree.links}
    assert ("host:E", "host:F") in link_pairs, "skipped link must pass through unchanged"
    # A warning must have been emitted for the skipped link
    assert any("no free label slot" in rec.message for rec in caplog.records)
