"""LaneTrackStrategy — Manhattan polylines through reserved lanes.

Consumes ``container.metadata.lane_grid`` populated by
``AdaptiveLayoutAlgorithm`` in ``lane_strategy='reserved'`` mode. Each
labeled logical link is replaced with a sequence of waypoints + sub-links
that bend along the row/col channels. One waypoint per link is marked
``hosts_label=true`` and carries the migrated metric refs / label_text.
"""

from __future__ import annotations

from collections.abc import Iterator

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LabelPlacement,
    LaneGrid,
    LayoutResult,
    NodeMetadata,
    NodeType,
    TopologyLink,
)
from zabbix_automap.routing._bitmap import ObstacleBitmap


class LaneTrackStrategy:
    name: str = "lane_track"

    def route(self, layout: LayoutResult) -> LayoutResult:
        tree = layout.tree
        root_grid = tree.root.metadata.lane_grid
        if root_grid is None:
            return layout

        nodes_by_id = {n.id: n for n in _walk(tree.root)}

        new_links: list[TopologyLink] = []
        for link in tree.links:
            src = nodes_by_id.get(link.source_id)
            tgt = nodes_by_id.get(link.target_id)
            if src is None or tgt is None or src.geometry is None or tgt.geometry is None:
                new_links.append(link)
                continue
            if link.label_placement == LabelPlacement.NONE and not link.label_override:
                new_links.append(link)
                continue

            src_cx = src.geometry.x + src.geometry.width // 2
            src_cy = src.geometry.y + src.geometry.height // 2
            tgt_cx = tgt.geometry.x + tgt.geometry.width // 2
            tgt_cy = tgt.geometry.y + tgt.geometry.height // 2

            row_lane_y = self._nearest_row_lane_y(root_grid, src_cy, tgt_cy)
            wp_a = self._make_waypoint(
                wp_id=f"wp:{link.source_id}:{link.target_id}:a",
                x=src_cx,
                y=row_lane_y,
                link=link,
            )
            wp_b = self._make_waypoint(
                wp_id=f"wp:{link.source_id}:{link.target_id}:b",
                x=tgt_cx,
                y=row_lane_y,
                link=link,
            )
            tree.root.children.append(wp_a)
            tree.root.children.append(wp_b)

            # Pick label-host: deterministic choice — wp_a (segments are equal length).
            self._migrate_label_to_waypoint(wp_a, link)

            new_links.append(self._segment(src.id, wp_a.id, link))
            new_links.append(self._segment(wp_a.id, wp_b.id, link))
            new_links.append(self._segment(wp_b.id, tgt.id, link))

        tree.links = new_links
        return layout

    def _build_obstacle_bitmap(
        self,
        layout: LayoutResult,
        *,
        label_band_px: int | None = None,
        cell_size: int | None = None,
    ) -> ObstacleBitmap:
        """Rasterise leaf icons + label dead-zones into an ObstacleBitmap.

        The dead zone directly below each icon is marked as obstacle so
        routing AND label placement avoid it. ``label_band_px`` defaults
        to a heuristic ``icon_size * 2`` when not given (refined in
        later tasks via per-scope RendererCapabilities).
        ``cell_size`` defaults to ``max(2, icon_size // 4)``.
        """
        icon_size = layout.icon_size
        band = label_band_px if label_band_px is not None else icon_size * 2
        cs = cell_size if cell_size is not None else max(2, icon_size // 4)

        bm = ObstacleBitmap(
            canvas_w=int(layout.canvas.width),
            canvas_h=int(layout.canvas.height),
            cell_size=cs,
        )
        for node in _walk(layout.tree.root):
            # only mark nodes that have geometry AND are leaves (no children)
            if node.geometry is None or node.children:
                continue
            # Skip waypoint nodes — they're not "physical" hosts and don't have
            # labels to protect at bitmap build time. (Waypoints get added later
            # by route().)
            if node.node_type == NodeType.WAYPOINT:
                continue
            g = node.geometry
            bm.mark_obstacle(g)
            bm.mark_label_zone(
                icon_x=g.x,
                icon_y=g.y,
                icon_w=g.width,
                icon_h=g.height,
                label_height=band,
            )
        return bm

    @staticmethod
    def _nearest_row_lane_y(grid: LaneGrid, src_y: int, tgt_y: int) -> int:
        midpoint = (src_y + tgt_y) // 2
        if not grid.rows:
            return midpoint
        return min((seg.y for seg in grid.rows), key=lambda y: abs(y - midpoint))

    @staticmethod
    def _make_waypoint(*, wp_id: str, x: int, y: int, link: TopologyLink) -> HierarchyNode:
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

    @staticmethod
    def _migrate_label_to_waypoint(wp: HierarchyNode, link: TopologyLink) -> None:
        wp.metadata.extra["hosts_label"] = "true"
        if link.label_override:
            wp.metadata.extra["label_text"] = link.label_override
        if link.in_metric is not None:
            wp.metadata.host_metrics["in"] = link.in_metric
        if link.out_metric is not None:
            wp.metadata.host_metrics["out"] = link.out_metric

    @staticmethod
    def _segment(src: str, tgt: str, parent: TopologyLink) -> TopologyLink:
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


def _walk(node: HierarchyNode) -> Iterator[HierarchyNode]:
    yield node
    for c in node.children:
        yield from _walk(c)
