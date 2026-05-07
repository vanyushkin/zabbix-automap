"""Adaptive layout algorithms.

This module hosts both:

- ``AdaptiveLayoutEngine`` — legacy implementation against ``models.HierarchyTree``,
  still used by the current pipeline (``main.py`` and the legacy renderer).
- ``AdaptiveLayoutAlgorithm`` — new implementation satisfying the
  ``LayoutAlgorithm`` Protocol. Consumes ``contracts.TopologyTree`` and writes
  typed ``Geometry`` objects to ``HierarchyNode.geometry``. Will replace the
  legacy engine once the pipeline switch lands in Phase 8.

The two implementations share the icon-sizing constants but otherwise mutate
different node shapes; they intentionally do not call each other.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass

from zabbix_automap.config.schema import LayoutConfig, MapConfig
from zabbix_automap.contracts import (
    Geometry,
    LayoutResult,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.contracts import (
    HierarchyNode as ContractsHierarchyNode,
)
from zabbix_automap.layout.engine import compute_layout
from zabbix_automap.models import HierarchyTree

logger = logging.getLogger(__name__)

ICON_SIZES: list[int] = [24, 48, 64, 96, 128]


# ── Legacy adaptive (consumed by main.py + old renderer) ────────────────────


@dataclass
class AdaptiveResult:
    host_size: int
    scale: float
    map_width: int
    map_height: int
    overflow: bool
    min_safe_width: int = 0
    min_safe_height: int = 0


def best_icon_size(cell_px: float) -> int:
    """Return the largest icon size (px) that fits within cell_px pixels."""
    fitting = [s for s in ICON_SIZES if s <= cell_px]
    return max(fitting) if fitting else ICON_SIZES[0]


class AdaptiveLayoutEngine:
    def compute(
        self,
        tree: HierarchyTree,
        layout_cfg: LayoutConfig,
        map_cfg: MapConfig,
    ) -> AdaptiveResult:
        if map_cfg.auto_size:
            return self._mode_b(tree, layout_cfg)
        return self._mode_a(tree, layout_cfg, map_cfg)

    def _mode_b(self, tree: HierarchyTree, layout_cfg: LayoutConfig) -> AdaptiveResult:
        compute_layout(tree, layout_cfg)
        return AdaptiveResult(
            host_size=layout_cfg.host_size,
            scale=1.0,
            map_width=tree.root.width,
            map_height=tree.root.height,
            overflow=False,
        )

    def _mode_a(
        self,
        tree: HierarchyTree,
        layout_cfg: LayoutConfig,
        map_cfg: MapConfig,
    ) -> AdaptiveResult:
        map_w, map_h = map_cfg.width, map_cfg.height
        padding = layout_cfg.padding

        # Determine how many root-level columns are possible (excludes gateways).
        root_regular = [c for c in tree.root.children if c.node_type != "gateway"]
        max_root_cols = min(len(root_regular), layout_cfg.max_columns) if root_regular else 1

        for icon_size in reversed(ICON_SIZES):
            # Try reducing root-level columns (wide → tall) until the layout fits.
            # This allows a topology with many location containers to stack
            # vertically when it would otherwise overflow horizontally.
            for root_cols in range(max_root_cols, 0, -1):
                sized_cfg = layout_cfg.model_copy(
                    update={"host_size": icon_size, "root_max_columns": root_cols}
                )
                compute_layout(tree, sized_cfg)
                scale = min(map_w / tree.root.width, map_h / tree.root.height)
                threshold = icon_size / (icon_size + padding)
                if scale >= threshold:
                    return AdaptiveResult(
                        host_size=icon_size,
                        scale=scale,
                        map_width=map_w,
                        map_height=map_h,
                        overflow=False,
                    )

        # Overflow: last loop iteration left tree laid out at 24px, root_cols=1.
        min_w, min_h = tree.root.width, tree.root.height
        scale_at_24 = min(map_w / min_w, map_h / min_h)
        logger.warning(
            "Map overflow: scale=%.2f with 24px icons — icons will overlap. "
            "Min safe canvas: %dx%d. Set map.auto_size: true or increase "
            "map.width/map.height.",
            scale_at_24,
            min_w,
            min_h,
        )
        return AdaptiveResult(
            host_size=24,
            scale=scale_at_24,
            map_width=map_w,
            map_height=map_h,
            overflow=True,
            min_safe_width=min_w,
            min_safe_height=min_h,
        )


# ── New adaptive algorithm satisfying LayoutAlgorithm Protocol ──────────────


# Approximate px width per character in Zabbix's default sysmap font.
_CHAR_PX = 5
# Space reserved below a gateway icon for its label text (hostname + IP line).
_LABEL_BELOW_ICON_PX = 36

# Node types rendered as a single icon (not a container rectangle).
_LEAF_TYPES: frozenset[NodeType] = frozenset(
    {NodeType.HOST, NodeType.GATEWAY, NodeType.INTERNET, NodeType.LOCALNET}
)


@dataclass
class _Rect:
    x: int = 0
    y: int = 0
    width: int = 0
    height: int = 0


class AdaptiveLayoutAlgorithm:
    """LayoutAlgorithm picking the largest icon size that avoids overlap.

    Algorithm (mirrors the legacy ``AdaptiveLayoutEngine``):

    - **auto_size mode**: lay out at ``host_size``, canvas = content dimensions,
      scale = 1.0.
    - **fixed-canvas mode**: try icon sizes 128 → 24, and within each icon size
      reduce root-level columns until ``scale >= icon / (icon + padding)``. The
      first fit wins.
    - On overflow (no icon size fits) the algorithm settles at 24 px and emits
      a warning; geometry is still populated so the caller can render the
      degenerate layout.
    """

    name: str = "adaptive"

    def __init__(
        self,
        *,
        padding: int = 40,
        host_size: int = 48,
        min_container_width: int = 200,
        min_container_height: int = 150,
        max_columns: int = 6,
        map_width: int = 1920,
        map_height: int = 1080,
        auto_size: bool = False,
    ) -> None:
        self._padding = padding
        self._host_size = host_size
        self._min_container_width = min_container_width
        self._min_container_height = min_container_height
        self._max_columns = max_columns
        self._map_width = map_width
        self._map_height = map_height
        self._auto_size = auto_size

    def compute(self, tree: TopologyTree, capabilities: RendererCapabilities) -> LayoutResult:
        del capabilities  # reserved for future per-renderer label-space heuristics
        if self._auto_size:
            return self._compute_auto_size(tree)
        return self._compute_fixed_canvas(tree)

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
            "auto_size mode.",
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

    # ── core layout (mirrors layout.engine.compute_layout) ───────────────────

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
        self._compute_size(tree.root, rects, host_size, root_max_columns)
        rects[id(tree.root)].x = 0
        rects[id(tree.root)].y = 0
        self._place_children(tree.root, rects, host_size, root_max_columns)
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
    ) -> None:
        rect = rects.setdefault(id(node), _Rect())

        if node.node_type in _LEAF_TYPES:
            rect.width = host_size
            rect.height = host_size
            return

        for child in node.children:
            self._compute_size(child, rects, host_size, root_max_columns)

        regular = [c for c in node.children if c.node_type != NodeType.GATEWAY]
        gateways = [c for c in node.children if c.node_type == NodeType.GATEWAY]
        padding = self._padding

        def _grid_dims(items: list[ContractsHierarchyNode]) -> tuple[int, int]:
            if not items:
                return 0, 0
            cols = self._effective_max_cols(node, len(items), root_max_columns)
            rows = math.ceil(len(items) / cols)

            leaf_items = [n for n in items if n.node_type in _LEAF_TYPES]
            max_leaf_w = max(
                (self._leaf_cell_width(n, host_size) for n in leaf_items),
                default=0,
            )

            max_row_w = 0
            for row_idx in range(rows):
                row_slice = items[row_idx * cols : (row_idx + 1) * cols]
                row_w = sum(
                    (max_leaf_w if n.node_type in _LEAF_TYPES else rects[id(n)].width) + padding
                    for n in row_slice
                )
                max_row_w = max(max_row_w, row_w)

            max_h = max(rects[id(n)].height for n in items)
            return max_row_w, rows * (max_h + padding)

        reg_w, reg_h = _grid_dims(regular)
        gw_w, gw_h = _grid_dims(gateways)

        inner_w = max(reg_w, gw_w, self._min_container_width - 2 * padding)
        inner_h = reg_h + (padding + gw_h + _LABEL_BELOW_ICON_PX if gateways else 0)
        inner_h = max(inner_h, self._min_container_height - 2 * padding)

        rect.width = inner_w + 2 * padding
        rect.height = inner_h + 2 * padding

    def _leaf_cell_width(self, node: ContractsHierarchyNode, host_size: int) -> int:
        lines = node.label.split("\n")
        label_w = max(len(line) * _CHAR_PX for line in lines)
        return max(host_size, label_w)

    def _place_children(
        self,
        node: ContractsHierarchyNode,
        rects: dict[int, _Rect],
        host_size: int,
        root_max_columns: int | None,
    ) -> None:
        if node.node_type in _LEAF_TYPES:
            return

        regular = [c for c in node.children if c.node_type != NodeType.GATEWAY]
        gateways = [c for c in node.children if c.node_type == NodeType.GATEWAY]
        padding = self._padding
        node_rect = rects[id(node)]

        cols = self._effective_max_cols(node, len(regular), root_max_columns) if regular else 1

        leaf_children = [c for c in regular if c.node_type in _LEAF_TYPES]
        max_leaf_cell_w = max(
            (self._leaf_cell_width(c, host_size) for c in leaf_children),
            default=0,
        )

        cursor_x = node_rect.x + padding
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
                cursor_x = node_rect.x + padding
                cursor_y += row_height + padding
                row_height = 0

        if gateways:
            gw_y = node_rect.y + node_rect.height - padding - host_size - _LABEL_BELOW_ICON_PX
            total_w = sum(rects[id(g)].width for g in gateways) + padding * (len(gateways) - 1)
            gw_x = node_rect.x + (node_rect.width - total_w) // 2
            for gw in gateways:
                gw_rect = rects[id(gw)]
                gw_rect.x = gw_x
                gw_rect.y = gw_y
                gw_x += gw_rect.width + padding

        for child in node.children:
            self._place_children(child, rects, host_size, root_max_columns)

    def _write_geometry(self, node: ContractsHierarchyNode, rects: dict[int, _Rect]) -> None:
        rect = rects[id(node)]
        node.geometry = Geometry(x=rect.x, y=rect.y, width=rect.width, height=rect.height)
        for child in node.children:
            self._write_geometry(child, rects)
