"""Layout density metric + density-aware A* cell-size mapping.

Density is host_count divided by canvas area in megapixels. Used to
seed the A* grid resolution: dense maps benefit from finer cells
(more grid nodes, slower A* but better path-finding through tight
corridors); sparse maps prefer coarser cells (faster A*).
"""

from __future__ import annotations

from zabbix_automap.contracts import LayoutResult, NodeType
from zabbix_automap.contracts.topology import HierarchyNode

_DENSITY_HIGH_THRESHOLD = 25.0  # hosts per megapixel; > this triggers ratio=16


def compute_density(layout: LayoutResult) -> float:
    """Hosts per megapixel of the post-layout canvas."""
    canvas_area_mpx = (layout.canvas.width * layout.canvas.height) / 1_000_000.0
    if canvas_area_mpx <= 0.0:
        return 0.0
    return _count_hosts(layout.tree.root) / canvas_area_mpx


def density_aware_cell_size_ratio(density: float) -> int:
    """Pick A* cell_size_ratio from layout density.

    Sparse maps (density <= 25.0 hosts/megapixel) -> ratio 8 (faster A*).
    Dense maps (density > 25.0) -> ratio 16 (finer grid).
    """
    if density > _DENSITY_HIGH_THRESHOLD:
        return 16
    return 8


def _count_hosts(node: HierarchyNode) -> int:
    """Recursively count HOST-typed nodes in the subtree."""
    if node.node_type == NodeType.HOST:
        return 1
    return sum(_count_hosts(c) for c in node.children)
