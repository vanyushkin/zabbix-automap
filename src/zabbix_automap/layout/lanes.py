"""Reserved-lane infrastructure for the adaptive layout algorithm.

Used only when ``AdaptiveLayoutAlgorithm`` is constructed with
``lane_strategy='reserved'``. ``populate_lane_grids`` walks the tree
and attaches a ``LaneGrid`` to each container's metadata;
``spread_for_lanes`` widens container geometry to make room for the
reserved lanes.

Both functions take and return a ``TopologyTree``. They may mutate
the tree in place; the orchestrator (``AdaptiveLayoutAlgorithm.compute``)
deep-copies its input upstream to keep callers' input untouched.
"""

from __future__ import annotations

from itertools import groupby

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LaneGrid,
    LaneSegment,
    NodeType,
    TopologyTree,
)
from zabbix_automap.contracts.render import RendererCapabilities


def populate_lane_grids(
    tree: TopologyTree,
    *,
    capabilities: RendererCapabilities,
    lane_width_px: int,
    outer_lane_width_px: int,
) -> TopologyTree:
    """Walk the tree and populate ``node.metadata.lane_grid`` on every container.

    ``lane_width_px`` is the resolved (effective) lane gap in pixels used
    between sibling pairs. ``outer_lane_width_px`` is the resolved outer
    perimeter band width.  Both values must be pre-computed concrete integers
    (not ``None``); the orchestrator resolves them before calling this function.
    """

    def _walk(node: HierarchyNode, *, is_root: bool) -> None:
        if node.node_type == NodeType.CONTAINER:
            grid = _build_lane_grid_for(
                node,
                is_root=is_root,
                outer_lane_width_px=outer_lane_width_px,
            )
            if grid.rows or grid.cols or grid.outer:
                node.metadata.lane_grid = grid
                node.metadata.extra["lanes_present"] = "true"
        for child in node.children:
            _walk(child, is_root=False)

    _walk(tree.root, is_root=True)
    return tree


def spread_for_lanes(
    tree: TopologyTree,
    *,
    capabilities: RendererCapabilities,
    lane_width_px: int,
    outer_lane_width_px: int,
) -> TopologyTree:
    """Widen container geometry to make room for reserved lanes.

    Post-layout pass: shift sibling rects apart by ``lane_width_px`` so a
    clean channel exists between every pair of adjacent rows/cols.

    ``lane_width_px`` and ``outer_lane_width_px`` are resolved concrete
    integers; the orchestrator computes them before calling this function.
    """
    gap = lane_width_px
    outer_gap = outer_lane_width_px

    def _spread(node: HierarchyNode) -> None:
        if node.geometry is None:
            return
        leaves = [c for c in node.children if c.geometry is not None]
        # Spread along x within each row (matching y).
        leaves_x = sorted(
            leaves,
            key=lambda n: (n.geometry.y, n.geometry.x) if n.geometry else (0, 0),
        )
        for _y, group_iter in groupby(leaves_x, key=lambda n: n.geometry.y if n.geometry else 0):
            group = sorted(group_iter, key=lambda n: n.geometry.x if n.geometry else 0)
            shift = 0
            for child in group[1:]:
                shift += gap
                _shift_subtree(child, dx=shift, dy=0)
        # Spread along y within each column (matching x AFTER row spread).
        leaves_y = sorted(
            leaves,
            key=lambda n: (n.geometry.x, n.geometry.y) if n.geometry else (0, 0),
        )
        for _x, group_iter in groupby(leaves_y, key=lambda n: n.geometry.x if n.geometry else 0):
            group = sorted(group_iter, key=lambda n: n.geometry.y if n.geometry else 0)
            shift = 0
            for child in group[1:]:
                shift += gap
                _shift_subtree(child, dx=0, dy=shift)
        # Recurse into containers
        for child in node.children:
            if child.node_type == NodeType.CONTAINER:
                _spread(child)

    _spread(tree.root)
    # Inflate root's geometry to absorb the spread + outer band.
    # Use ALL descendants (not just direct children) so that container
    # children shifted rightward by recursive spreading are counted —
    # container geometries are not updated during _spread and would
    # otherwise underreport the true extent.
    if tree.root.geometry is not None:

        def _all_extents(
            node: HierarchyNode,
        ) -> list[tuple[int, int]]:
            """Return (right, bottom) for every non-root node with geometry."""
            pairs: list[tuple[int, int]] = []
            if node.geometry is not None and node is not tree.root:
                g = node.geometry
                pairs.append((g.x + g.width, g.y + g.height))
            for child in node.children:
                pairs.extend(_all_extents(child))
            return pairs

        extents = _all_extents(tree.root)
        extents_w = max((w for w, _h in extents), default=tree.root.geometry.width)
        extents_h = max((h for _w, h in extents), default=tree.root.geometry.height)
        tree.root.geometry = Geometry(
            x=tree.root.geometry.x,
            y=tree.root.geometry.y,
            width=extents_w + outer_gap,
            height=extents_h + outer_gap,
        )

    return tree


def _shift_subtree(node: HierarchyNode, *, dx: int, dy: int) -> None:
    """Recursively shift ``node`` and all its descendants by ``(dx, dy)``."""
    if node.geometry is not None:
        node.geometry = Geometry(
            x=node.geometry.x + dx,
            y=node.geometry.y + dy,
            width=node.geometry.width,
            height=node.geometry.height,
        )
    for child in node.children:
        _shift_subtree(child, dx=dx, dy=dy)


def _build_lane_grid_for(
    container: HierarchyNode,
    *,
    is_root: bool,
    outer_lane_width_px: int,
) -> LaneGrid:
    """Walk the children's geometries and emit a ``LaneSegment`` between each
    consecutive pair sharing a row (vertical gap → col-lane) or column
    (horizontal gap → row-lane). For the root, also emit four outer
    perimeter ``LaneSegment``s."""
    if container.geometry is None:
        return LaneGrid(rows=(), cols=(), outer=())
    cg = container.geometry
    leaves = [c for c in container.children if c.geometry is not None]
    cols: list[LaneSegment] = []
    rows: list[LaneSegment] = []
    # Vertical channels between same-row siblings (gaps along x).
    leaves_by_y = sorted(
        leaves,
        key=lambda n: (n.geometry.y, n.geometry.x) if n.geometry else (0, 0),
    )
    for _y, group_iter in groupby(leaves_by_y, key=lambda n: n.geometry.y if n.geometry else 0):
        group = sorted(group_iter, key=lambda n: n.geometry.x if n.geometry else 0)
        for left, right in zip(group, group[1:], strict=False):
            lg, rg = left.geometry, right.geometry
            if lg is None or rg is None:
                continue
            gap_x = (lg.x + lg.width + rg.x) // 2
            cols.append(
                LaneSegment(
                    axis="vertical",
                    x=gap_x,
                    y=lg.y,
                    length=lg.height,
                    container_id=container.id,
                )
            )
    # Horizontal channels between same-column siblings (gaps along y).
    leaves_by_x = sorted(
        leaves,
        key=lambda n: (n.geometry.x, n.geometry.y) if n.geometry else (0, 0),
    )
    for _x, group_iter in groupby(leaves_by_x, key=lambda n: n.geometry.x if n.geometry else 0):
        group = sorted(group_iter, key=lambda n: n.geometry.y if n.geometry else 0)
        for top, bot in zip(group, group[1:], strict=False):
            tg, bg = top.geometry, bot.geometry
            if tg is None or bg is None:
                continue
            gap_y = (tg.y + tg.height + bg.y) // 2
            rows.append(
                LaneSegment(
                    axis="horizontal",
                    x=tg.x,
                    y=gap_y,
                    length=tg.width,
                    container_id=container.id,
                )
            )
    outer: tuple[LaneSegment, ...] = ()
    if is_root:
        w = outer_lane_width_px
        outer = (
            LaneSegment(
                axis="horizontal",
                x=cg.x,
                y=cg.y - w // 2,
                length=cg.width,
                container_id=container.id,
            ),
            LaneSegment(
                axis="horizontal",
                x=cg.x,
                y=cg.y + cg.height + w // 2,
                length=cg.width,
                container_id=container.id,
            ),
            LaneSegment(
                axis="vertical",
                x=cg.x - w // 2,
                y=cg.y,
                length=cg.height,
                container_id=container.id,
            ),
            LaneSegment(
                axis="vertical",
                x=cg.x + cg.width + w // 2,
                y=cg.y,
                length=cg.height,
                container_id=container.id,
            ),
        )
    return LaneGrid(rows=tuple(rows), cols=tuple(cols), outer=outer)
