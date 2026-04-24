from __future__ import annotations

import math

from zabbix_automap.config.schema import LayoutConfig
from zabbix_automap.models import HierarchyNode, HierarchyTree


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
        cols = min(len(items), cfg.max_columns)
        rows = math.ceil(len(items) / cols)
        max_w = max(n.width for n in items)
        max_h = max(n.height for n in items)
        return cols * (max_w + cfg.padding), rows * (max_h + cfg.padding)

    reg_w, reg_h = _grid_dims(regular)
    gw_w, gw_h = _grid_dims(gateways)

    inner_w = max(reg_w, gw_w, cfg.min_container_width - 2 * cfg.padding)
    inner_h = reg_h + (cfg.padding + gw_h if gateways else 0)
    inner_h = max(inner_h, cfg.min_container_height - 2 * cfg.padding)

    node.width = inner_w + 2 * cfg.padding
    node.height = inner_h + 2 * cfg.padding


def _place_children(node: HierarchyNode, cfg: LayoutConfig) -> None:
    if node.node_type in ("host", "gateway", "internet"):
        return

    regular = [c for c in node.children if c.node_type != "gateway"]
    gateways = [c for c in node.children if c.node_type == "gateway"]

    cols = min(len(regular), cfg.max_columns) if regular else 1
    cursor_x = node.x + cfg.padding
    cursor_y = node.y + cfg.padding
    col = 0
    row_height = 0

    for child in regular:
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
        gw_y = node.y + node.height - cfg.padding - cfg.host_size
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
