"""GapFillStrategy — single label-host waypoint per labeled link.

For per-client maps where the layout is dense (no reserved lanes). Scans
the canvas for free rectangles via ``ObstacleBitmap`` and places ONE
label-host waypoint per labeled link near link midpoint. Unlabeled links
pass through untouched (Zabbix draws straight lines).
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Sequence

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
from zabbix_automap.routing._waypoint import segment, walk_nodes

logger = logging.getLogger(__name__)

_LABEL_W = 96
_LABEL_H = 56
# Per the precision tradeoff in routing/_waypoint.build_obstacle_bitmap:
# GapFill needs only midpoint-rect placement, so a coarser grid (ratio=4)
# is sufficient.
_CELL_RATIO = 4


def _fallback_offset_position(
    link: TopologyLink,
    src_geom: Geometry,
    tgt_geom: Geometry,
    mid_x: int,
    mid_y: int,
) -> tuple[int, int]:
    """Compute perpendicular-offset waypoint position when gap_fill fails.

    Uses a deterministic hash of (source_id, target_id) to vary the offset
    direction and magnitude — different links get different fallback positions
    so multiple straight-line labels don't stack.
    """
    sx = src_geom.x + src_geom.width // 2
    sy = src_geom.y + src_geom.height // 2
    tx = tgt_geom.x + tgt_geom.width // 2
    ty = tgt_geom.y + tgt_geom.height // 2
    dx = tx - sx
    dy = ty - sy
    norm = (dx * dx + dy * dy) ** 0.5
    if norm < 1.0:  # degenerate (src == tgt)
        return mid_x, mid_y

    # Perpendicular unit vector (rotate 90° CCW): (-dy, dx) / norm
    perp_x = -dy / norm
    perp_y = dx / norm

    # Stable signed offset in [-1.0, +1.0] derived from link hash.
    # usedforsecurity=False: non-cryptographic use — deterministic waypoint placement.
    h = hashlib.md5(f"{link.source_id}:{link.target_id}".encode(), usedforsecurity=False).digest()
    hv = (int.from_bytes(h[:4], "big") % 1000) / 500.0 - 1.0
    # Scale to [-50, +50] px; guarantee non-zero
    offset = int(hv * 50.0)
    if offset == 0:
        offset = 20

    return mid_x + int(perp_x * offset), mid_y + int(perp_y * offset)


class GapFillStrategy:
    """One label-host waypoint per labeled link, placed in the nearest free canvas rectangle.

    Unlabeled links stay straight (Zabbix draws them).
    """

    name: str = "gap_fill"

    def route(self, layout: LayoutResult) -> LayoutResult:
        """Route every labeled link (delegates to ``route_subset``)."""
        return self.route_subset(layout, layout.tree.links)

    def route_subset(
        self,
        layout: LayoutResult,
        links: Sequence[TopologyLink],
    ) -> LayoutResult:
        """Insert a label-host waypoint per labeled link in ``links`` near its midpoint.

        Unlabeled links pass through untouched. If the bitmap has no free
        rectangle near the midpoint, a deterministic perpendicular-offset
        fallback position is used instead so labels on cramped layouts don't
        stack. Links in ``layout.tree.links`` outside ``links`` are left
        untouched.
        """
        if not links:
            return layout

        tree = layout.tree
        canvas = layout.canvas
        icon_size = layout.icon_size
        cell_size = max(4, icon_size // _CELL_RATIO)

        bitmap = ObstacleBitmap(canvas_w=canvas.width, canvas_h=canvas.height, cell_size=cell_size)
        nodes_by_id: dict[str, HierarchyNode] = {}
        for node in walk_nodes(tree.root):
            nodes_by_id[node.id] = node
            if (
                node.node_type
                in (NodeType.HOST, NodeType.GATEWAY, NodeType.INTERNET, NodeType.LOCALNET)
                and node.geometry is not None
            ):
                bitmap.mark_obstacle(node.geometry)
                bitmap.mark_obstacle(
                    Geometry(
                        x=node.geometry.x,
                        y=node.geometry.y + node.geometry.height,
                        width=node.geometry.width,
                        height=_LABEL_H,
                    )
                )

        subset_ids = {id(link) for link in links}
        new_links: list[TopologyLink] = [link for link in tree.links if id(link) not in subset_ids]
        for link in links:
            src = nodes_by_id.get(link.source_id)
            tgt = nodes_by_id.get(link.target_id)
            if src is None or tgt is None or src.geometry is None or tgt.geometry is None:
                new_links.append(link)
                continue
            if link.label_placement == LabelPlacement.NONE and not link.label_override:
                new_links.append(link)
                continue

            mid_x = (
                src.geometry.x + src.geometry.width // 2 + tgt.geometry.x + tgt.geometry.width // 2
            ) // 2
            mid_y = (
                src.geometry.y
                + src.geometry.height // 2
                + tgt.geometry.y
                + tgt.geometry.height // 2
            ) // 2
            placement = bitmap.find_nearest_free(
                cx=mid_x,
                cy=mid_y,
                label_w=_LABEL_W,
                label_h=_LABEL_H,
                max_radius=2 * icon_size,
            )
            if placement is None:
                # Fallback: place waypoint at midpoint with stable perpendicular offset.
                # Different links get different offsets (deterministic hash-based) so
                # multiple straight-line fallbacks don't stack their labels.
                wx, wy = _fallback_offset_position(link, src.geometry, tgt.geometry, mid_x, mid_y)
                logger.warning(
                    "gap_fill: no free area for %s->%s; using perpendicular-offset fallback "
                    "at (%d,%d)",
                    link.source_id,
                    link.target_id,
                    wx,
                    wy,
                )
            else:
                wx, wy = placement

            wp_id = f"wp:{link.source_id}:{link.target_id}"
            wp = HierarchyNode(
                id=wp_id,
                label="",
                node_type=NodeType.WAYPOINT,
                geometry=Geometry(x=wx - 12, y=wy - 12, width=24, height=24),
                metadata=NodeMetadata(
                    kind="waypoint",
                    applied_rules=["edge_router"],
                    extra={
                        "original_link": f"{link.source_id}->{link.target_id}",
                        "hosts_label": "true",
                    },
                ),
            )
            if link.label_override:
                wp.metadata.extra["label_text"] = link.label_override
            if link.in_metric is not None:
                wp.metadata.host_metrics["in"] = link.in_metric
            if link.out_metric is not None:
                wp.metadata.host_metrics["out"] = link.out_metric
            tree.root.children.append(wp)

            new_links.append(segment(link.source_id, wp_id, link))
            new_links.append(segment(wp_id, link.target_id, link))

        tree.links = new_links
        return layout
