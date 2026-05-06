from __future__ import annotations

import math

from zabbix_automap.config.schema import LayoutConfig
from zabbix_automap.models import HierarchyNode, HierarchyTree

# Approximate px width per character and buffer for Zabbix status suffix ("OK").
# Used to widen host cells so that label text does not spill over into adjacent cells.
_CHAR_PX = 7
_STATUS_PX = 30
# Space reserved below a gateway icon for its label text (hostname + IP line).
_LABEL_BELOW_ICON_PX = 36


def _cell_width(node: HierarchyNode, cfg: LayoutConfig) -> int:
    """Return the cell width needed to fully display this node's label.

    For leaf nodes (host/gateway/internet) the cell must be wide enough to
    show the icon AND the label text.  For containers we use the computed
    node.width so that container grids behave the same as before.
    """
    if node.node_type in ("host", "gateway", "internet"):
        lines = node.label.split("\n")
        label_w = max(len(line) * _CHAR_PX for line in lines) + _STATUS_PX
        return max(cfg.host_size, label_w)
    return node.width


def _effective_max_cols(node: HierarchyNode, item_count: int, cfg: LayoutConfig) -> int:
    """Max columns for this node's children grid, respecting root_max_columns."""
    if node.id == "root" and cfg.root_max_columns is not None:
        return min(item_count, cfg.root_max_columns)
    return min(item_count, cfg.max_columns)


def _compute_size(node: HierarchyNode, cfg: LayoutConfig) -> None:
    if node.node_type in ("host", "gateway", "internet"):
        node.width = cfg.host_size
        node.height = cfg.host_size
        return

    for child in node.children:
        _compute_size(child, cfg)

    regular = [c for c in node.children if c.node_type != "gateway"]
    gateways = [c for c in node.children if c.node_type == "gateway"]

    def _grid_dims(items: list[HierarchyNode]) -> tuple[int, int]:
        if not items:
            return 0, 0
        cols = _effective_max_cols(node, len(items), cfg)
        rows = math.ceil(len(items) / cols)
        max_w = max(_cell_width(n, cfg) for n in items)
        max_h = max(n.height for n in items)
        return cols * (max_w + cfg.padding), rows * (max_h + cfg.padding)

    reg_w, reg_h = _grid_dims(regular)
    gw_w, gw_h = _grid_dims(gateways)

    inner_w = max(reg_w, gw_w, cfg.min_container_width - 2 * cfg.padding)
    inner_h = reg_h + (cfg.padding + gw_h + _LABEL_BELOW_ICON_PX if gateways else 0)
    inner_h = max(inner_h, cfg.min_container_height - 2 * cfg.padding)

    node.width = inner_w + 2 * cfg.padding
    node.height = inner_h + 2 * cfg.padding


def _place_children(node: HierarchyNode, cfg: LayoutConfig) -> None:
    if node.node_type in ("host", "gateway", "internet"):
        return

    regular = [c for c in node.children if c.node_type != "gateway"]
    gateways = [c for c in node.children if c.node_type == "gateway"]

    cols = _effective_max_cols(node, len(regular), cfg) if regular else 1

    # For leaf-node grids use uniform label-aware cell widths so that host
    # name labels never spill over into the neighbouring cell.
    leaf_children = [c for c in regular if c.node_type in ("host", "gateway", "internet")]
    max_leaf_cell_w = max((_cell_width(c, cfg) for c in leaf_children), default=0)

    cursor_x = node.x + cfg.padding
    cursor_y = node.y + cfg.padding
    col = 0
    row_height = 0

    for child in regular:
        if child.node_type in ("host", "gateway", "internet"):
            # Centre the icon within the uniform label-aware cell.
            child.x = cursor_x + (max_leaf_cell_w - cfg.host_size) // 2
            child.y = cursor_y
            row_height = max(row_height, child.height)
            col += 1
            cursor_x += max_leaf_cell_w + cfg.padding
        else:
            # Container children keep their own width; left-align within the grid.
            child.x = cursor_x
            child.y = cursor_y
            row_height = max(row_height, child.height)
            col += 1
            cursor_x += child.width + cfg.padding

        if col >= cols:
            col = 0
            cursor_x = node.x + cfg.padding
            cursor_y += row_height + cfg.padding
            row_height = 0

    if gateways:
        gw_y = node.y + node.height - cfg.padding - cfg.host_size - _LABEL_BELOW_ICON_PX
        total_w = sum(g.width for g in gateways) + cfg.padding * (len(gateways) - 1)
        gw_x = node.x + (node.width - total_w) // 2
        for gw in gateways:
            gw.x = gw_x
            gw.y = gw_y
            gw_x += gw.width + cfg.padding

    for child in node.children:
        _place_children(child, cfg)


def compute_layout(tree: HierarchyTree, cfg: LayoutConfig) -> None:
    """Mutate HierarchyTree nodes in-place with x, y, width, height."""
    _compute_size(tree.root, cfg)
    tree.root.x = 0
    tree.root.y = 0
    _place_children(tree.root, cfg)
