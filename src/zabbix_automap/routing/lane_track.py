"""LaneTrackStrategy — Manhattan polylines through reserved lanes.

Consumes ``container.metadata.lane_grid`` populated by
``AdaptiveLayoutAlgorithm`` in ``lane_strategy='reserved'`` mode. Each
labeled logical link is replaced with a sequence of waypoints + sub-links
that bend along the row/col channels. One waypoint per link is marked
``hosts_label=true`` and carries the migrated metric refs / label_text.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from zabbix_automap.contracts import (
    LabelPlacement,
    LaneGrid,
    LayoutResult,
    TopologyLink,
)
from zabbix_automap.routing._bitmap import ObstacleBitmap
from zabbix_automap.routing._waypoint import (
    build_obstacle_bitmap,
    make_waypoint,
    migrate_label_to_waypoint,
    segment,
    walk_nodes,
)
from zabbix_automap.routing.base import RoutingPreconditionError

logger = logging.getLogger(__name__)


class LaneTrackStrategy:
    """Manhattan polylines that bend along reserved row/column lanes set by the layout algorithm."""

    name: str = "lane_track"

    def route(self, layout: LayoutResult) -> LayoutResult:
        """Route every labeled link (delegates to ``route_subset``)."""
        return self.route_subset(layout, layout.tree.links)

    def route_subset(
        self,
        layout: LayoutResult,
        links: Sequence[TopologyLink],
    ) -> LayoutResult:
        """Replace each labeled link in ``links`` with waypoints on the nearest reserved row lane.

        Unlabeled links pass through untouched. If no free label slot is found
        on the row lane between source and target, the link also passes through
        with a warning — per the Protocol fallback contract. Links in
        ``layout.tree.links`` outside ``links`` are left untouched. The
        ``lane_strategy='reserved'`` precondition is checked unconditionally.
        """
        tree = layout.tree
        root_grid = tree.root.metadata.lane_grid
        if root_grid is None:
            raise RoutingPreconditionError(
                "LaneTrackStrategy requires lane_strategy='reserved'; "
                "got a layout with no populated lane_grid"
            )

        if not links:
            return layout

        nodes_by_id = {n.id: n for n in walk_nodes(tree.root)}

        # Build obstacle bitmap once: icon bbox + label dead-zone for every leaf.
        # Subsequent labeled waypoints add their own label zones to this bitmap as
        # they're placed, so cross-link label collisions are avoided.
        bitmap = self._build_obstacle_bitmap(layout)
        label_w = 96
        label_h = 56
        label_band = layout.icon_size * 2  # same heuristic used in _build_obstacle_bitmap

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

            src_cx = src.geometry.x + src.geometry.width // 2
            src_cy = src.geometry.y + src.geometry.height // 2
            tgt_cx = tgt.geometry.x + tgt.geometry.width // 2
            tgt_cy = tgt.geometry.y + tgt.geometry.height // 2

            row_lane_y = self._nearest_row_lane_y(root_grid, src_cy, tgt_cy)

            # Search for a free slot along the row lane between src and tgt
            wp_a_x = self._find_free_label_slot(
                bitmap=bitmap,
                row_y=row_lane_y,
                x_min=min(src_cx, tgt_cx),
                x_max=max(src_cx, tgt_cx),
                label_w=label_w,
                label_h=label_h,
            )
            if wp_a_x is None:
                logger.warning(
                    "lane_track: no free label slot for %s->%s on row y=%d; "
                    "skipping link (downstream renderer draws straight line)",
                    link.source_id,
                    link.target_id,
                    row_lane_y,
                )
                new_links.append(link)
                continue

            wp_a = make_waypoint(
                wp_id=f"wp:{link.source_id}:{link.target_id}:a",
                x=wp_a_x,
                y=row_lane_y,
                link=link,
            )
            wp_b = make_waypoint(
                wp_id=f"wp:{link.source_id}:{link.target_id}:b",
                x=tgt_cx,
                y=row_lane_y,
                link=link,
            )
            tree.root.children.append(wp_a)
            tree.root.children.append(wp_b)

            # Pick label-host: deterministic choice — wp_a (segments are equal length).
            migrate_label_to_waypoint(wp_a, link)

            # Mark wp_a's own label zone as obstacle so subsequent labels don't collide.
            # _make_waypoint always sets geometry, so this assertion always holds.
            assert wp_a.geometry is not None
            bitmap.mark_label_zone(
                icon_x=wp_a.geometry.x,
                icon_y=wp_a.geometry.y,
                icon_w=wp_a.geometry.width,
                icon_h=wp_a.geometry.height,
                label_height=label_band,
            )

            new_links.append(segment(src.id, wp_a.id, link))
            new_links.append(segment(wp_a.id, wp_b.id, link))
            new_links.append(segment(wp_b.id, tgt.id, link))

        tree.links = new_links
        return layout

    def _find_free_label_slot(
        self,
        *,
        bitmap: ObstacleBitmap,
        row_y: int,
        x_min: int,
        x_max: int,
        label_w: int,
        label_h: int,
        step: int = 8,
    ) -> int | None:
        """Search the row-lane for a horizontal x where a label_w×label_h rect
        centered at (x, row_y) fits without overlapping any obstacle.

        Returns the x-coordinate of a free slot, or None if no free slot exists
        in [x_min, x_max].
        """
        if x_max - x_min < label_w:
            # Range too small for the label rect; treat as fail
            return None
        # Try midpoint first, then expand outward (so shorter detours preferred)
        midpoint = (x_min + x_max) // 2
        candidates = [midpoint]
        offset = step
        while offset < (x_max - x_min) // 2:
            candidates.append(midpoint - offset)
            candidates.append(midpoint + offset)
            offset += step
        for x in candidates:
            if x < x_min + label_w // 2 or x > x_max - label_w // 2:
                continue
            if bitmap.is_free_rect(cx=x, cy=row_y, w=label_w, h=label_h):
                return x
        return None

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
        ``cell_size`` defaults to ``max(2, icon_size // 8)`` — finer grid
        gives LaneTrack more detour options at high density (matches the
        tuned A* default; calibrated v1.8 M9).
        """
        icon_size = layout.icon_size
        band = label_band_px if label_band_px is not None else icon_size * 2
        # Per routing/_waypoint.build_obstacle_bitmap precision tradeoff:
        # LaneTrack needs fine routing precision for polyline threading (ratio=8).
        cs = cell_size if cell_size is not None else max(2, icon_size // 8)
        return build_obstacle_bitmap(layout, cell_size=cs, label_band_px=band)

    @staticmethod
    def _nearest_row_lane_y(grid: LaneGrid, src_y: int, tgt_y: int) -> int:
        midpoint = (src_y + tgt_y) // 2
        if not grid.rows:
            return midpoint
        return min((seg.y for seg in grid.rows), key=lambda y: abs(y - midpoint))
