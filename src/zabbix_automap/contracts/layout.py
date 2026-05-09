"""Layout types. Output of LayoutEngine."""

from __future__ import annotations

from dataclasses import dataclass

from zabbix_automap.contracts.topology import TopologyTree


@dataclass(frozen=True)
class Geometry:
    """Axis-aligned rectangle in absolute canvas pixel coordinates."""

    x: int
    y: int
    width: int
    height: int


@dataclass
class LayoutResult:
    """TopologyTree with geometry computed by LayoutEngine."""

    tree: TopologyTree
    canvas: Geometry
    icon_size: int
    scale: float
