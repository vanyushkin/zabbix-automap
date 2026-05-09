"""Shared waypoint / segment / obstacle helpers used by every routing strategy.

Each strategy (LaneTrack, GapFill, A*) materializes its routed polylines
into the same node/link shape: ``WAYPOINT`` HierarchyNodes with a 24×24
geometry, plus ``TopologyLink`` segments that thread through them. These
helpers centralize that shape so the strategies don't drift apart.
"""

from __future__ import annotations

from collections.abc import Iterator

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LabelPlacement,
    LayoutResult,
    NodeMetadata,
    NodeType,
    TopologyLink,
)
from zabbix_automap.routing._bitmap import ObstacleBitmap


def make_waypoint(*, wp_id: str, x: int, y: int, link: TopologyLink) -> HierarchyNode:
    """Build a 24×24 WAYPOINT node centered at ``(x, y)``."""
    return HierarchyNode(
        id=wp_id,
        label="",
        node_type=NodeType.WAYPOINT,
        geometry=Geometry(x=x - 12, y=y - 12, width=24, height=24),
        metadata=NodeMetadata(
            kind="waypoint",
            applied_rules=["edge_router"],
            extra={
                "original_link": f"{link.source_id}->{link.target_id}",
                "hosts_label": "false",
            },
        ),
    )


def migrate_label_to_waypoint(wp: HierarchyNode, link: TopologyLink) -> None:
    """Move the link's label + metric refs onto a waypoint node in-place."""
    wp.metadata.extra["hosts_label"] = "true"
    if link.label_override:
        wp.metadata.extra["label_text"] = link.label_override
    if link.in_metric is not None:
        wp.metadata.host_metrics["in"] = link.in_metric
    if link.out_metric is not None:
        wp.metadata.host_metrics["out"] = link.out_metric


def segment(src: str, tgt: str, parent: TopologyLink) -> TopologyLink:
    """Build one unlabeled chain segment derived from ``parent``."""
    return TopologyLink(
        source_id=src,
        target_id=tgt,
        lca_node_id=parent.lca_node_id,
        in_metric=None,
        out_metric=None,
        label_placement=LabelPlacement.NONE,
        label_override="",
        applied_rules=[*parent.applied_rules, "edge_router"],
    )


def walk_nodes(node: HierarchyNode) -> Iterator[HierarchyNode]:
    """Pre-order walk over a HierarchyNode tree."""
    yield node
    for child in node.children:
        yield from walk_nodes(child)


def build_obstacle_bitmap(
    layout: LayoutResult,
    *,
    cell_size: int,
    label_band_px: int,
) -> ObstacleBitmap:
    """Rasterise leaf icons + label dead-zones into an ``ObstacleBitmap``.

    Skips containers (non-leaf nodes) and waypoint nodes — neither marks
    obstacles for the routing grid. Each remaining leaf has its icon
    rectangle marked plus a label zone of ``label_band_px`` height below.

    ``cell_size`` is per-strategy. Strategies that need fine routing
    precision (LaneTrack, AStar — they snake polylines around obstacles)
    pass ``max(2, icon_size // 8)``. Strategies that only need a single
    waypoint placement near a midpoint (GapFill) pass a coarser
    ``max(4, icon_size // 4)`` — finer precision wouldn't help since the
    decision is one bounding-box check per candidate position.
    """
    bitmap = ObstacleBitmap(
        canvas_w=int(layout.canvas.width),
        canvas_h=int(layout.canvas.height),
        cell_size=cell_size,
    )
    for node in walk_nodes(layout.tree.root):
        if node.geometry is None or node.children:
            continue
        if node.node_type == NodeType.WAYPOINT:
            continue
        g = node.geometry
        bitmap.mark_obstacle(g)
        bitmap.mark_label_zone(
            icon_x=g.x,
            icon_y=g.y,
            icon_w=g.width,
            icon_h=g.height,
            label_height=label_band_px,
        )
    return bitmap
