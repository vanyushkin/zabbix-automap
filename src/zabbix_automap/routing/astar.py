"""Stdlib A* orthogonal routing strategy (M5).

4-connected grid; per-step cost = 1 + bend_penalty * is_bend +
crossing_penalty * cell_already_on_polyline. heapq priority queue,
Manhattan heuristic. Multi-link orchestration sorts links by
descending Manhattan length so longer (more structurally important)
links get the best lanes; subsequent links treat prior polylines as
soft obstacles.

Task 2 lands the skeleton + registry entry. Tasks 3-7 wire the actual
search and multi-link orchestration.
"""

from __future__ import annotations

import heapq
import logging
from collections.abc import Iterator
from dataclasses import dataclass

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
from zabbix_automap.routing._grid import GridCoord, is_bend, neighbors_4

logger = logging.getLogger(__name__)


@dataclass
class AStarRoutingStrategy:
    """A* edge routing on a 4-connected grid."""

    cell_size_ratio: int = 8
    bend_penalty: int = 2
    crossing_penalty: int = 10
    max_search_iters: int = 50_000
    use_cache: bool = True
    name: str = "astar"

    def route(self, layout: LayoutResult) -> LayoutResult:
        if not layout.tree.links:
            return layout

        if not self.use_cache:
            polylines = self._compute_polylines(layout)
            return self._materialize_polylines(layout, polylines)

        # cache path
        from zabbix_automap.routing._cache import (
            compute_routing_hash,
            load_polylines,
            save_polylines,
        )

        h = compute_routing_hash(layout, strategy_name=self.name)
        cached = load_polylines(h)
        if cached is not None:
            return self._materialize_polylines(layout, cached)
        polylines = self._compute_polylines(layout)
        save_polylines(h, polylines)
        return self._materialize_polylines(layout, polylines)

    def _compute_polylines(
        self,
        layout: LayoutResult,
    ) -> dict[str, list[tuple[int, int]]]:
        """Phase A: run A* per link; return {link_key: polyline_cells}."""
        bitmap = self._build_obstacle_bitmap(layout)
        nodes_by_id = {n.id: n for n in _walk_astar(layout.tree.root)}

        # Greedy: longer Manhattan-distance links first
        def _link_dist(link: TopologyLink) -> int:
            src = nodes_by_id.get(link.source_id)
            tgt = nodes_by_id.get(link.target_id)
            if src is None or tgt is None or src.geometry is None or tgt.geometry is None:
                return 0
            sx = src.geometry.x + src.geometry.width // 2
            sy = src.geometry.y + src.geometry.height // 2
            tx = tgt.geometry.x + tgt.geometry.width // 2
            ty = tgt.geometry.y + tgt.geometry.height // 2
            return abs(sx - tx) + abs(sy - ty)

        sorted_links = sorted(layout.tree.links, key=_link_dist, reverse=True)

        used_cells: set[tuple[int, int]] = set()
        polylines: dict[str, list[tuple[int, int]]] = {}

        for link in sorted_links:
            src = nodes_by_id.get(link.source_id)
            tgt = nodes_by_id.get(link.target_id)
            if src is None or tgt is None or src.geometry is None or tgt.geometry is None:
                continue
            if link.label_placement == LabelPlacement.NONE and not link.label_override:
                continue

            cs = bitmap.cell_size
            # Use icon-edge cells rather than icon-center cells.
            # On production icon_size=24 / cell_size=6, a 24×24 icon
            # spans 5×5 cells and the center cell has all 4 cardinal
            # neighbors inside the obstacle — making the center
            # unreachable from outside. Routing from the icon's boundary
            # cell on the side facing the target lets A* escape
            # immediately into free space.
            tgt_cx = (tgt.geometry.x + tgt.geometry.width // 2) // cs
            tgt_cy = (tgt.geometry.y + tgt.geometry.height // 2) // cs
            src_cx = (src.geometry.x + src.geometry.width // 2) // cs
            src_cy = (src.geometry.y + src.geometry.height // 2) // cs
            src_cell = _icon_edge_cell(src.geometry, tgt_cx, tgt_cy, cs)
            tgt_cell = _icon_edge_cell(tgt.geometry, src_cx, src_cy, cs)

            polyline = self._astar_path(bitmap, src_cell, tgt_cell, soft_obstacles=used_cells)
            if polyline is None:
                logger.warning(
                    "astar: no path for %s→%s; falling back to direct link",
                    link.source_id,
                    link.target_id,
                )
                continue

            used_cells.update(polyline)
            polylines[_link_key(link)] = polyline

        return polylines

    def _materialize_polylines(
        self,
        layout: LayoutResult,
        polylines: dict[str, list[tuple[int, int]]],
    ) -> LayoutResult:
        """Phase B: from polylines, build waypoint nodes + segment links.

        Links that don't appear in ``polylines`` are kept as-is (either
        unlabeled, missing geometry, or A* fell back to direct line).
        """
        cs = max(2, layout.icon_size // self.cell_size_ratio)
        new_links: list[TopologyLink] = []

        for link in layout.tree.links:
            key = _link_key(link)
            polyline = polylines.get(key)
            if polyline is None:
                # Either unlabeled, missing geometry, or A* fallback
                new_links.append(link)
                continue

            bend_idxs = _bend_indices(polyline)
            if not bend_idxs:
                # Straight line — no waypoints needed; keep original link
                new_links.append(link)
                continue

            wps: list[HierarchyNode] = []
            for i, idx in enumerate(bend_idxs):
                cx, cy = polyline[idx]
                wp_x = cx * cs + cs // 2
                wp_y = cy * cs + cs // 2
                wp = self._make_waypoint(
                    wp_id=f"wp:astar:{link.source_id}:{link.target_id}:{i}",
                    x=wp_x,
                    y=wp_y,
                    link=link,
                )
                wps.append(wp)
                layout.tree.root.children.append(wp)

            # First waypoint hosts the label (matches LaneTrack convention)
            self._migrate_label_to_waypoint(wps[0], link)

            # Build the chain: src → wp[0] → wp[1] → ... → tgt
            chain = [link.source_id, *(w.id for w in wps), link.target_id]
            for s_id, t_id in zip(chain, chain[1:], strict=False):
                new_links.append(self._segment(s_id, t_id, link))

        layout.tree.links = new_links
        return layout

    def _build_obstacle_bitmap(
        self,
        layout: LayoutResult,
        *,
        label_band_px: int | None = None,
    ) -> ObstacleBitmap:
        """Rasterise leaf icons + label dead-zones into an ObstacleBitmap.

        Mirrors LaneTrackStrategy._build_obstacle_bitmap. The label band
        defaults to ``icon_size * 2`` heuristic; per-scope tuning is a
        future task.
        """
        icon_size = layout.icon_size
        band = label_band_px if label_band_px is not None else icon_size * 2
        cell_size = max(2, icon_size // self.cell_size_ratio)

        bm = ObstacleBitmap(
            canvas_w=int(layout.canvas.width),
            canvas_h=int(layout.canvas.height),
            cell_size=cell_size,
        )
        for node in _walk_astar(layout.tree.root):
            if node.geometry is None or node.children:
                continue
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

    def _astar_path(
        self,
        bitmap: ObstacleBitmap,
        src: tuple[int, int],
        tgt: tuple[int, int],
        *,
        soft_obstacles: set[tuple[int, int]] | None = None,
    ) -> list[tuple[int, int]] | None:
        """Return the cheapest 4-connected polyline from src to tgt cell.

        soft_obstacles: cells already used by prior polylines; passing
        through them costs ``crossing_penalty`` extra, but is allowed.
        Returns None when no path exists or max_search_iters is exceeded.
        """
        soft = soft_obstacles or set()
        src_cell = GridCoord(*src)
        tgt_cell = GridCoord(*tgt)

        # Endpoints must be reachable: don't bail if obstacle-marked, but
        # neighbors-of-neighbors must respect the bitmap.
        open_heap: list[tuple[int, int, GridCoord, tuple[int, int] | None]] = []
        counter = 0
        heapq.heappush(
            open_heap,
            (_manhattan(src_cell, tgt_cell), counter, src_cell, None),
        )

        g_score: dict[GridCoord, int] = {src_cell: 0}
        came_from: dict[GridCoord, GridCoord] = {}
        iters = 0

        while open_heap:
            if iters >= self.max_search_iters:
                logger.warning(
                    "astar: hit max_search_iters=%d for %s→%s",
                    self.max_search_iters,
                    src,
                    tgt,
                )
                return None
            iters += 1
            _f, _i, current, prev_dir = heapq.heappop(open_heap)
            if current == tgt_cell:
                return _reconstruct(came_from, current)

            for n in neighbors_4(current):
                # Hard obstacle: skip unless this is the target endpoint
                if n != tgt_cell and not bitmap.is_free_cell(n.cx, n.cy):
                    continue
                this_dir = (n.cx - current.cx, n.cy - current.cy)
                step_cost = 1
                if is_bend(prev_dir, this_dir):
                    step_cost += self.bend_penalty
                if (n.cx, n.cy) in soft:
                    step_cost += self.crossing_penalty

                tentative_g = g_score[current] + step_cost
                if tentative_g < g_score.get(n, 10**9):
                    g_score[n] = tentative_g
                    came_from[n] = current
                    f = tentative_g + _manhattan(n, tgt_cell)
                    counter += 1
                    heapq.heappush(open_heap, (f, counter, n, this_dir))

        return None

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


def _icon_edge_cell(g: Geometry, other_cx: int, other_cy: int, cs: int) -> tuple[int, int]:
    """Return the cell at the icon boundary facing ``(other_cx, other_cy)``.

    For a horizontal link the exit is from the left or right edge of the
    icon; for a vertical link from the top or bottom edge.  The returned
    cell may itself be an obstacle (it sits on the icon perimeter), but A*
    treats start/end cells as special: it only requires that *neighbours*
    of non-endpoint cells are free, so routing begins by escaping the
    perimeter cell into free space immediately.
    """
    icon_cx = (g.x + g.width // 2) // cs
    icon_cy = (g.y + g.height // 2) // cs
    dx = other_cx - icon_cx
    dy = other_cy - icon_cy

    if abs(dx) >= abs(dy):
        # Horizontal-dominant: exit through the left or right face
        if dx >= 0:
            return (g.x + g.width) // cs, icon_cy
        return max(0, g.x // cs - 1), icon_cy
    # Vertical-dominant: exit through the top or bottom face
    if dy >= 0:
        return icon_cx, (g.y + g.height) // cs
    return icon_cx, max(0, g.y // cs - 1)


def _walk_astar(node: HierarchyNode) -> Iterator[HierarchyNode]:
    yield node
    for c in node.children:
        yield from _walk_astar(c)


def _link_key(link: TopologyLink) -> str:
    """Stable string key for a link, used as cache map key."""
    return f"{link.source_id}->{link.target_id}"


def _bend_indices(polyline: list[tuple[int, int]]) -> list[int]:
    """Indices in polyline where direction changes. Excludes endpoints."""
    if len(polyline) < 3:
        return []
    bends: list[int] = []
    for i in range(1, len(polyline) - 1):
        d_prev = (
            polyline[i][0] - polyline[i - 1][0],
            polyline[i][1] - polyline[i - 1][1],
        )
        d_next = (
            polyline[i + 1][0] - polyline[i][0],
            polyline[i + 1][1] - polyline[i][1],
        )
        if d_prev != d_next:
            bends.append(i)
    return bends


def _manhattan(a: GridCoord, b: GridCoord) -> int:
    return abs(a.cx - b.cx) + abs(a.cy - b.cy)


def _reconstruct(
    came_from: dict[GridCoord, GridCoord], current: GridCoord
) -> list[tuple[int, int]]:
    path: list[tuple[int, int]] = [(current.cx, current.cy)]
    while current in came_from:
        current = came_from[current]
        path.append((current.cx, current.cy))
    path.reverse()
    return path
