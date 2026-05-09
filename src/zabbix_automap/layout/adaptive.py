"""Adaptive layout algorithm.

Implements :class:`LayoutAlgorithm` for the pipeline. Picks the largest icon
size from :data:`ICON_SIZES` that yields a layout fitting the configured
canvas without overlap; falls back to 24 px and emits a warning on overflow.
"""

from __future__ import annotations

import copy
import logging
import math
from dataclasses import dataclass
from itertools import groupby
from typing import Literal

from zabbix_automap.contracts import (
    Geometry,
    LaneGrid,
    LaneSegment,
    LayoutResult,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.contracts import (
    HierarchyNode as ContractsHierarchyNode,
)

logger = logging.getLogger(__name__)

ICON_SIZES: list[int] = [24, 48, 64, 96, 128]

# Node types rendered as a single icon (not a container rectangle).
_LEAF_TYPES: frozenset[NodeType] = frozenset(
    {
        NodeType.HOST,
        NodeType.GATEWAY,
        NodeType.INTERNET,
        NodeType.LOCALNET,
        NodeType.REFERENCE,
    }
)


def _is_bottom_hinted(node: ContractsHierarchyNode) -> bool:
    """A node lays out at the bottom of its parent if it carries
    ``geometry_hint='bottom'`` OR is a legacy ``NodeType.GATEWAY`` without
    any other geometry hint.

    The GATEWAY check is retained so existing callers without the hint
    still get the bottom-row treatment; new producers should set
    ``geometry_hint='bottom'`` instead. A GATEWAY that carries any of the
    other hint families (``left-edge``, ``right-edge``, ``right``) is NOT
    treated as bottom — the explicit hint wins.
    """
    if node.metadata.geometry_hint == "bottom":
        return True
    if node.node_type != NodeType.GATEWAY:
        return False
    return node.metadata.geometry_hint is None


def _is_left_edge_hinted(node: ContractsHierarchyNode) -> bool:
    """A node is left-anchored if it carries ``geometry_hint='left-edge'``."""
    return node.metadata.geometry_hint == "left-edge"


def _is_right_edge_hinted(node: ContractsHierarchyNode) -> bool:
    """A node is right-anchored if it carries ``geometry_hint='right-edge'``."""
    return node.metadata.geometry_hint == "right-edge"


def _is_right_hinted(node: ContractsHierarchyNode) -> bool:
    """A node sits to the left of any ``right-edge`` sibling when
    ``geometry_hint='right'`` is set. With no ``right-edge`` sibling, sits in
    the rightmost column itself.
    """
    return node.metadata.geometry_hint == "right"


@dataclass
class _Rect:
    x: int = 0
    y: int = 0
    width: int = 0
    height: int = 0


class AdaptiveLayoutAlgorithm:
    """LayoutAlgorithm picking the largest icon size that avoids overlap.

    Algorithm:

    - **fit_to_content mode** (``canvas_strategy="fit_to_content"``): lay out at
      ``host_size``, canvas = content dimensions, scale = 1.0.
    - **fit_to_screen mode** (``canvas_strategy="fit_to_screen"``): try icon sizes
      128 -> 24, and within each icon size reduce root-level columns until
      ``scale >= icon / (icon + padding)``. The first fit wins.
    - On overflow (no icon size fits) the algorithm settles at 24 px and emits
      a warning; geometry is still populated so the caller can render the
      degenerate layout.
    """

    name: str = "adaptive"

    def __init__(
        self,
        *,
        padding: int = 56,
        padding_by_depth: list[int] | None = None,
        host_size: int = 48,
        min_container_width: int = 200,
        min_container_height: int = 150,
        max_columns: int = 6,
        map_width: int = 1920,
        map_height: int = 1080,
        canvas_strategy: Literal["fit_to_content", "fit_to_screen"] = "fit_to_screen",
        lane_strategy: Literal["dense", "reserved"] = "dense",
        lane_width_px: int | None = None,
        outer_lane_width_px: int | None = None,
    ) -> None:
        self._padding = padding
        self._padding_by_depth = padding_by_depth
        self._host_size = host_size
        self._min_container_width = min_container_width
        self._min_container_height = min_container_height
        self._max_columns = max_columns
        self._map_width = map_width
        self._map_height = map_height
        self._canvas_strategy = canvas_strategy
        self._lane_strategy = lane_strategy
        self._lane_width_px = lane_width_px
        self._outer_lane_width_px = outer_lane_width_px
        self._leaf_cell_cache: dict[tuple[int, str], int] = {}
        self._caps: RendererCapabilities = RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=None,
            supports_dynamic_metrics=False,
            supports_explicit_layout=True,
        )

    def _padding_at_depth(self, depth: int) -> int:
        if self._padding_by_depth is None:
            return self._padding
        idx = min(depth, len(self._padding_by_depth) - 1)
        return self._padding_by_depth[idx]

    def compute(self, tree: TopologyTree, capabilities: RendererCapabilities) -> LayoutResult:
        """Assign geometry to every node in ``tree`` and return a ``LayoutResult``."""
        # Iterative callers (StagedSearchStrategy, SmartSearchStrategy) re-use the
        # same TopologyTree across many compute() invocations. Earlier in-place
        # mutation accumulated stale geometry + lane reservations between calls.
        # Deep-copying at entry guarantees compute() is referentially transparent
        # over the input tree (F-5).
        tree = copy.deepcopy(tree)
        self._caps = capabilities
        self._leaf_cell_cache.clear()
        if self._canvas_strategy == "fit_to_content":
            result = self._compute_auto_size(tree)
        else:
            result = self._compute_fixed_canvas(tree)
        if self._lane_strategy == "reserved":
            self._spread_for_lanes(tree.root, caps=capabilities)
            self._populate_lane_grids(tree.root, capabilities)
            root_geom = tree.root.geometry
            if root_geom is not None:
                outer = self._effective_outer_lane_width(capabilities)
                result.canvas = Geometry(
                    x=0,
                    y=0,
                    width=max(result.canvas.width, root_geom.width) + 2 * outer,
                    height=max(result.canvas.height, root_geom.height) + 2 * outer,
                )
        return result

    # ── auto-size mode (canvas = content) ────────────────────────────────────

    def _compute_auto_size(self, tree: TopologyTree) -> LayoutResult:
        rects = self._lay_out(tree, host_size=self._host_size, root_max_columns=None)
        self._write_geometry(tree.root, rects)
        root_rect = rects[id(tree.root)]
        return LayoutResult(
            tree=tree,
            canvas=Geometry(x=0, y=0, width=root_rect.width, height=root_rect.height),
            icon_size=self._host_size,
            scale=1.0,
        )

    # ── fixed-canvas mode (adaptive icon size) ───────────────────────────────

    def _compute_fixed_canvas(self, tree: TopologyTree) -> LayoutResult:
        map_w, map_h = self._map_width, self._map_height
        padding = self._padding

        root_regular = [c for c in tree.root.children if c.node_type != NodeType.GATEWAY]
        max_root_cols = min(len(root_regular), self._max_columns) if root_regular else 1

        last_rects: dict[int, _Rect] = {}
        for icon_size in reversed(ICON_SIZES):
            for root_cols in range(max_root_cols, 0, -1):
                last_rects = self._lay_out(tree, host_size=icon_size, root_max_columns=root_cols)
                root_rect = last_rects[id(tree.root)]
                scale = min(map_w / root_rect.width, map_h / root_rect.height)
                threshold = icon_size / (icon_size + padding)
                if scale >= threshold:
                    self._write_geometry(tree.root, last_rects)
                    return LayoutResult(
                        tree=tree,
                        canvas=Geometry(x=0, y=0, width=map_w, height=map_h),
                        icon_size=icon_size,
                        scale=scale,
                    )

        # Overflow: settled at 24 px, 1 col. last_rects holds that layout.
        self._write_geometry(tree.root, last_rects)
        root_rect = last_rects[id(tree.root)]
        scale_at_24 = min(map_w / root_rect.width, map_h / root_rect.height)
        logger.warning(
            "Map overflow: scale=%.2f with 24px icons — icons will overlap. "
            "Min safe canvas: %dx%d. Increase map_width/map_height or use "
            "canvas_strategy='fit_to_content'.",
            scale_at_24,
            root_rect.width,
            root_rect.height,
        )
        return LayoutResult(
            tree=tree,
            canvas=Geometry(x=0, y=0, width=map_w, height=map_h),
            icon_size=24,
            scale=scale_at_24,
        )

    # ── core layout ──────────────────────────────────────────────────────────

    def _lay_out(
        self,
        tree: TopologyTree,
        *,
        host_size: int,
        root_max_columns: int | None,
    ) -> dict[int, _Rect]:
        """Compute mutable rectangles for every node in the tree.

        Returns a dict keyed by ``id(node)`` so we can mutate freely without
        touching the frozen ``Geometry`` dataclass on the node itself.
        """
        rects: dict[int, _Rect] = {}
        self._compute_size(tree.root, rects, host_size, root_max_columns, depth=0)
        rects[id(tree.root)].x = 0
        rects[id(tree.root)].y = 0
        self._place_children(tree.root, rects, host_size, root_max_columns, depth=0)
        return rects

    def _effective_max_cols(
        self,
        node: ContractsHierarchyNode,
        item_count: int,
        root_max_columns: int | None,
    ) -> int:
        if node.id == "root" and root_max_columns is not None:
            return min(item_count, root_max_columns)
        return min(item_count, self._max_columns)

    def _compute_size(
        self,
        node: ContractsHierarchyNode,
        rects: dict[int, _Rect],
        host_size: int,
        root_max_columns: int | None,
        *,
        depth: int,
    ) -> None:
        rect = rects.setdefault(id(node), _Rect())

        if node.node_type in _LEAF_TYPES:
            rect.width = host_size
            rect.height = host_size
            return

        for child in node.children:
            self._compute_size(child, rects, host_size, root_max_columns, depth=depth + 1)

        left_edge = [c for c in node.children if _is_left_edge_hinted(c)]
        right_edge = [c for c in node.children if _is_right_edge_hinted(c)]
        right = [c for c in node.children if _is_right_hinted(c)]
        non_special = [
            c
            for c in node.children
            if not _is_left_edge_hinted(c)
            and not _is_right_edge_hinted(c)
            and not _is_right_hinted(c)
        ]
        regular = [c for c in non_special if not _is_bottom_hinted(c)]
        gateways = [c for c in non_special if _is_bottom_hinted(c)]
        padding = self._padding_at_depth(depth)

        reg_w, reg_h = self._grid_dims(
            regular,
            node=node,
            rects=rects,
            host_size=host_size,
            root_max_columns=root_max_columns,
            padding=padding,
        )
        gw_w, gw_h = self._gateway_dims(
            gateways,
            node=node,
            rects=rects,
            host_size=host_size,
            root_max_columns=root_max_columns,
            padding=padding,
        )
        left_w, left_h = self._edge_children_dims(left_edge, rects, padding)
        right_edge_w, right_edge_h = self._edge_children_dims(right_edge, rects, padding)
        right_w, right_h = self._edge_children_dims(right, rects, padding)

        offset_x = (
            (left_w + padding if left_edge else 0)
            + (right_edge_w + padding if right_edge else 0)
            + (right_w + padding if right else 0)
        )
        # F-1: container header label sizing — the title band sits on top of
        # the inner content, so the rectangle must be at least as wide as the
        # rendered label text and tall enough to host the band itself.
        container_label_w = len(node.label) * self._caps.font_char_px
        container_label_h = self._caps.container_label_px
        inner_w = max(
            reg_w + offset_x,
            gw_w,
            container_label_w,
            self._min_container_width - 2 * padding,
        )
        inner_h = max(reg_h, left_h, right_h, right_edge_h, container_label_h)
        if gateways:
            inner_h += padding + gw_h + self._caps.label_below_icon_px
        inner_h = max(inner_h, self._min_container_height - 2 * padding)

        rect.width = inner_w + 2 * padding
        rect.height = inner_h + 2 * padding

    def _grid_dims(
        self,
        items: list[ContractsHierarchyNode],
        *,
        node: ContractsHierarchyNode,
        rects: dict[int, _Rect],
        host_size: int,
        root_max_columns: int | None,
        padding: int,
    ) -> tuple[int, int]:
        """Return (max_row_width, total_height) for ``items`` laid out as a grid
        under ``node`` at the active ``host_size`` and column cap."""
        if not items:
            return 0, 0
        cols = self._effective_max_cols(node, len(items), root_max_columns)
        rows = math.ceil(len(items) / cols)

        leaf_items = [n for n in items if n.node_type in _LEAF_TYPES]
        max_leaf_w = max(
            (self._leaf_cell_width(n, host_size) for n in leaf_items),
            default=0,
        )

        row_heights: list[int] = []
        max_row_w = 0
        for row_idx in range(rows):
            row_slice = items[row_idx * cols : (row_idx + 1) * cols]
            row_w = sum(
                (max_leaf_w if n.node_type in _LEAF_TYPES else rects[id(n)].width) + padding
                for n in row_slice
            )
            max_row_w = max(max_row_w, row_w)
            row_heights.append(max(rects[id(n)].height for n in row_slice))
        total_h = sum(row_heights) + padding * len(row_heights)
        return max_row_w, total_h

    def _gateway_dims(
        self,
        gateways: list[ContractsHierarchyNode],
        *,
        node: ContractsHierarchyNode,
        rects: dict[int, _Rect],
        host_size: int,
        root_max_columns: int | None,
        padding: int,
    ) -> tuple[int, int]:
        """Return (width, height) of the bottom-row gateway band.

        Gateways currently flow through the same grid sizing as regular
        children; the wrapper exists so ``_compute_size`` can read as
        "regular grid + gateway band + edge columns" without exposing the
        identity at the call site.
        """
        return self._grid_dims(
            gateways,
            node=node,
            rects=rects,
            host_size=host_size,
            root_max_columns=root_max_columns,
            padding=padding,
        )

    @staticmethod
    def _edge_children_dims(
        edge_children: list[ContractsHierarchyNode],
        rects: dict[int, _Rect],
        padding: int,
    ) -> tuple[int, int]:
        """Return (max_width, total_height) for a vertical stack of
        edge-pinned children separated by ``padding``.

        The width is the widest child rect (each edge column sizes to its
        widest member). The height is the sum of child heights with
        ``padding`` between adjacent siblings; an empty stack returns
        ``(0, 0)``.
        """
        if not edge_children:
            return 0, 0
        max_w = max(rects[id(c)].width for c in edge_children)
        total_h = (
            sum(rects[id(c)].height for c in edge_children) + (len(edge_children) - 1) * padding
        )
        return max_w, total_h

    def _leaf_cell_width(self, node: ContractsHierarchyNode, host_size: int) -> int:
        cache_key = (host_size, node.id)
        cached = self._leaf_cell_cache.get(cache_key)
        if cached is not None:
            return cached
        lines = node.label.split("\n")
        label_w = max(len(line) * self._caps.font_char_px for line in lines)
        # F-12: pad the label by 2 * label_horizontal_margin_px so adjacent
        # cells in the same row keep a real inter-label gap. Zabbix's actual
        # rendered text is slightly wider than `len * font_char_px` predicts
        # (proportional font), so a 0-px theoretical gap can become a visual
        # overlap (vm-mos-00-00 vs router-mos-00 in per-client maps).
        margin = 2 * self._caps.label_horizontal_margin_px
        result = max(host_size, label_w + margin)
        self._leaf_cell_cache[cache_key] = result
        return result

    def _place_children(
        self,
        node: ContractsHierarchyNode,
        rects: dict[int, _Rect],
        host_size: int,
        root_max_columns: int | None,
        *,
        depth: int,
    ) -> None:
        if node.node_type in _LEAF_TYPES:
            return

        left_edge = [c for c in node.children if _is_left_edge_hinted(c)]
        right_edge = [c for c in node.children if _is_right_edge_hinted(c)]
        right = [c for c in node.children if _is_right_hinted(c)]
        non_special = [
            c
            for c in node.children
            if not _is_left_edge_hinted(c)
            and not _is_right_edge_hinted(c)
            and not _is_right_hinted(c)
        ]
        regular = [c for c in non_special if not _is_bottom_hinted(c)]
        gateways = [c for c in non_special if _is_bottom_hinted(c)]
        padding = self._padding_at_depth(depth)
        node_rect = rects[id(node)]

        left_col_width = self._place_left_edge(rects, left_edge, node_rect, padding)
        right_edge_col_width = self._place_right_edge(rects, right_edge, node_rect, padding)
        right_col_width = self._place_right(rects, right, node_rect, padding, right_edge_col_width)
        offset_x = left_col_width + padding if left_edge else 0
        right_reserve = right_edge_col_width + (padding if right_edge else 0)
        right_reserve += right_col_width + (padding if right else 0)
        original_width = node_rect.width
        try:
            node_rect.width = original_width - right_reserve
            self._place_regular_grid(
                node=node,
                rects=rects,
                regular=regular,
                host_size=host_size,
                root_max_columns=root_max_columns,
                padding=padding,
                offset_x=offset_x,
            )
        finally:
            node_rect.width = original_width
        self._place_gateways(rects, gateways, node_rect, padding, host_size)

        for child in node.children:
            self._place_children(child, rects, host_size, root_max_columns, depth=depth + 1)

    @staticmethod
    def _place_left_edge(
        rects: dict[int, _Rect],
        left_edge: list[ContractsHierarchyNode],
        node_rect: _Rect,
        padding: int,
    ) -> int:
        """Stack left-edge children vertically in the leftmost column. Return their column width."""
        cursor_y = node_rect.y + padding
        max_w = 0
        for child in left_edge:
            child_rect = rects[id(child)]
            child_rect.x = node_rect.x + padding
            child_rect.y = cursor_y
            max_w = max(max_w, child_rect.width)
            cursor_y += child_rect.height + padding
        return max_w

    @staticmethod
    def _place_right_edge(
        rects: dict[int, _Rect],
        right_edge: list[ContractsHierarchyNode],
        node_rect: _Rect,
        padding: int,
    ) -> int:
        """Stack right-edge children vertically in the rightmost column.

        Return the column width.
        """
        if not right_edge:
            return 0
        max_w = max(rects[id(c)].width for c in right_edge)
        col_x = node_rect.x + node_rect.width - padding - max_w
        cursor_y = node_rect.y + padding
        for child in right_edge:
            child_rect = rects[id(child)]
            child_rect.x = col_x
            child_rect.y = cursor_y
            cursor_y += child_rect.height + padding
        return max_w

    @staticmethod
    def _place_right(
        rects: dict[int, _Rect],
        right: list[ContractsHierarchyNode],
        node_rect: _Rect,
        padding: int,
        right_edge_col_width: int,
    ) -> int:
        """Stack right-hinted children one column to the left of any right-edge column.

        With no right-edge sibling (``right_edge_col_width == 0``), the right
        column itself sits flush at the rightmost position.
        """
        if not right:
            return 0
        max_w = max(rects[id(c)].width for c in right)
        if right_edge_col_width:
            right_edge_left_x = node_rect.x + node_rect.width - padding - right_edge_col_width
            col_x = right_edge_left_x - padding - max_w
        else:
            col_x = node_rect.x + node_rect.width - padding - max_w
        cursor_y = node_rect.y + padding
        for child in right:
            child_rect = rects[id(child)]
            child_rect.x = col_x
            child_rect.y = cursor_y
            cursor_y += child_rect.height + padding
        return max_w

    def _place_regular_grid(
        self,
        *,
        node: ContractsHierarchyNode,
        rects: dict[int, _Rect],
        regular: list[ContractsHierarchyNode],
        host_size: int,
        root_max_columns: int | None,
        padding: int,
        offset_x: int,
    ) -> None:
        """Place non-left-edge, non-gateway children in a grid offset to the right of left_edge."""
        node_rect = rects[id(node)]
        cols = self._effective_max_cols(node, len(regular), root_max_columns) if regular else 1
        leaf_children = [c for c in regular if c.node_type in _LEAF_TYPES]
        max_leaf_cell_w = max(
            (self._leaf_cell_width(c, host_size) for c in leaf_children),
            default=0,
        )
        cursor_x = node_rect.x + padding + offset_x
        cursor_y = node_rect.y + padding
        col = 0
        row_height = 0
        for child in regular:
            child_rect = rects[id(child)]
            if child.node_type in _LEAF_TYPES:
                child_rect.x = cursor_x + (max_leaf_cell_w - host_size) // 2
                child_rect.y = cursor_y
                row_height = max(row_height, child_rect.height)
                col += 1
                cursor_x += max_leaf_cell_w + padding
            else:
                child_rect.x = cursor_x
                child_rect.y = cursor_y
                row_height = max(row_height, child_rect.height)
                col += 1
                cursor_x += child_rect.width + padding
            if col >= cols:
                col = 0
                cursor_x = node_rect.x + padding + offset_x
                cursor_y += row_height + padding
                row_height = 0

    def _place_gateways(
        self,
        rects: dict[int, _Rect],
        gateways: list[ContractsHierarchyNode],
        node_rect: _Rect,
        padding: int,
        host_size: int,
    ) -> None:
        """Place gateway-hinted children at the bottom of the parent."""
        if not gateways:
            return
        gw_y = node_rect.y + node_rect.height - padding - host_size - self._caps.label_below_icon_px
        total_w = sum(rects[id(g)].width for g in gateways) + padding * (len(gateways) - 1)
        gw_x = node_rect.x + (node_rect.width - total_w) // 2
        for gw in gateways:
            gw_rect = rects[id(gw)]
            gw_rect.x = gw_x
            gw_rect.y = gw_y
            gw_x += gw_rect.width + padding

    def _effective_lane_width(self, caps: RendererCapabilities) -> int:
        if self._lane_width_px is not None:
            return self._lane_width_px
        return self._host_size + caps.label_below_icon_px + 16

    def _effective_outer_lane_width(self, caps: RendererCapabilities) -> int:
        if self._outer_lane_width_px is not None:
            return self._outer_lane_width_px
        return int(self._effective_lane_width(caps) * 1.5)

    def _shift_subtree(self, node: ContractsHierarchyNode, *, dx: int, dy: int) -> None:
        if node.geometry is not None:
            node.geometry = Geometry(
                x=node.geometry.x + dx,
                y=node.geometry.y + dy,
                width=node.geometry.width,
                height=node.geometry.height,
            )
        for child in node.children:
            self._shift_subtree(child, dx=dx, dy=dy)

    def _spread_for_lanes(
        self, root: ContractsHierarchyNode, *, caps: RendererCapabilities
    ) -> None:
        """Post-layout pass: shift sibling rects apart by lane_width_px so a
        clean channel exists between every pair of adjacent rows/cols."""
        gap = self._effective_lane_width(caps)
        outer_gap = self._effective_outer_lane_width(caps)

        def _spread(node: ContractsHierarchyNode) -> None:
            if node.geometry is None:
                return
            leaves = [c for c in node.children if c.geometry is not None]
            # Spread along x within each row (matching y).
            leaves_x = sorted(
                leaves,
                key=lambda n: (n.geometry.y, n.geometry.x) if n.geometry else (0, 0),
            )
            for _y, group_iter in groupby(
                leaves_x, key=lambda n: n.geometry.y if n.geometry else 0
            ):
                group = sorted(group_iter, key=lambda n: n.geometry.x if n.geometry else 0)
                shift = 0
                for child in group[1:]:
                    shift += gap
                    self._shift_subtree(child, dx=shift, dy=0)
            # Spread along y within each column (matching x AFTER row spread).
            leaves_y = sorted(
                leaves,
                key=lambda n: (n.geometry.x, n.geometry.y) if n.geometry else (0, 0),
            )
            for _x, group_iter in groupby(
                leaves_y, key=lambda n: n.geometry.x if n.geometry else 0
            ):
                group = sorted(group_iter, key=lambda n: n.geometry.y if n.geometry else 0)
                shift = 0
                for child in group[1:]:
                    shift += gap
                    self._shift_subtree(child, dx=0, dy=shift)
            # Recurse into containers
            for child in node.children:
                if child.node_type == NodeType.CONTAINER:
                    _spread(child)

        _spread(root)
        # Inflate root's geometry to absorb the spread + outer band.
        # Use ALL descendants (not just direct children) so that container
        # children shifted rightward by recursive spreading are counted —
        # container geometries are not updated during _spread and would
        # otherwise underreport the true extent.
        if root.geometry is not None:

            def _all_extents(
                node: ContractsHierarchyNode,
            ) -> list[tuple[int, int]]:
                """Return (right, bottom) for every non-root node with geometry."""
                pairs: list[tuple[int, int]] = []
                if node.geometry is not None and node is not root:
                    g = node.geometry
                    pairs.append((g.x + g.width, g.y + g.height))
                for child in node.children:
                    pairs.extend(_all_extents(child))
                return pairs

            extents = _all_extents(root)
            extents_w = max((w for w, _h in extents), default=root.geometry.width)
            extents_h = max((h for _w, h in extents), default=root.geometry.height)
            root.geometry = Geometry(
                x=root.geometry.x,
                y=root.geometry.y,
                width=extents_w + outer_gap,
                height=extents_h + outer_gap,
            )

    def _build_lane_grid_for(
        self,
        container: ContractsHierarchyNode,
        *,
        is_root: bool,
        caps: RendererCapabilities,
    ) -> LaneGrid:
        """Walk the children's geometries and emit a LaneSegment between each
        consecutive pair sharing a row (vertical gap → col-lane) or column
        (horizontal gap → row-lane). For the root, also emit four outer
        perimeter LaneSegments."""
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
            w = self._effective_outer_lane_width(caps)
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

    def _populate_lane_grids(
        self, root: ContractsHierarchyNode, caps: RendererCapabilities
    ) -> None:
        """Walk the tree and stamp lane_grid + lanes_present marker on every
        container that carries a non-empty grid."""

        def _walk(node: ContractsHierarchyNode, *, is_root: bool) -> None:
            if node.node_type == NodeType.CONTAINER:
                grid = self._build_lane_grid_for(node, is_root=is_root, caps=caps)
                if grid.rows or grid.cols or grid.outer:
                    node.metadata.lane_grid = grid
                    node.metadata.extra["lanes_present"] = "true"
            for child in node.children:
                _walk(child, is_root=False)

        _walk(root, is_root=True)

    def _write_geometry(self, node: ContractsHierarchyNode, rects: dict[int, _Rect]) -> None:
        rect = rects[id(node)]
        node.geometry = Geometry(x=rect.x, y=rect.y, width=rect.width, height=rect.height)
        for child in node.children:
            self._write_geometry(child, rects)
