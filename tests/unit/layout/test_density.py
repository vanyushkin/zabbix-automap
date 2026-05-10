"""Density formula + cell_size_ratio mapping."""

from __future__ import annotations

from zabbix_automap.contracts import HierarchyNode, NodeMetadata, NodeType, TopologyTree
from zabbix_automap.contracts.layout import Geometry, LayoutResult
from zabbix_automap.layout.density import (
    compute_density,
    density_aware_cell_size_ratio,
)


def _layout(host_count: int, canvas_w: int = 1920, canvas_h: int = 1080) -> LayoutResult:
    hosts = [
        HierarchyNode(
            id=f"h{i}",
            label=f"h{i}",
            node_type=NodeType.HOST,
            children=[],
            metadata=NodeMetadata(),
        )
        for i in range(host_count)
    ]
    root = HierarchyNode(
        id="root",
        label="",
        node_type=NodeType.CONTAINER,
        children=hosts,
        metadata=NodeMetadata(),
    )
    return LayoutResult(
        tree=TopologyTree(root=root, links=[]),
        canvas=Geometry(x=0, y=0, width=canvas_w, height=canvas_h),
        icon_size=64,
        scale=1.0,
    )


def test_compute_density_zero_hosts() -> None:
    layout = _layout(host_count=0)
    assert compute_density(layout) == 0.0


def test_compute_density_typical() -> None:
    layout = _layout(host_count=20, canvas_w=2000, canvas_h=1000)
    # 20 hosts / (2000*1000 / 1_000_000) = 20 / 2.0 = 10.0
    assert compute_density(layout) == 10.0


def test_compute_density_dense() -> None:
    layout = _layout(host_count=50, canvas_w=1000, canvas_h=1000)
    # 50 / 1.0 = 50.0
    assert compute_density(layout) == 50.0


def test_density_ratio_sparse() -> None:
    assert density_aware_cell_size_ratio(5.0) == 8


def test_density_ratio_at_boundary() -> None:
    """Density exactly 25.0 stays at 8 (strict >)."""
    assert density_aware_cell_size_ratio(25.0) == 8


def test_density_ratio_dense() -> None:
    assert density_aware_cell_size_ratio(26.0) == 16
    assert density_aware_cell_size_ratio(100.0) == 16
