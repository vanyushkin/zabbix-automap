from __future__ import annotations

from zabbix_automap.contracts.layout import Geometry, LayoutResult
from zabbix_automap.contracts.topology import HierarchyNode, NodeType, TopologyTree


class TestGeometry:
    def test_construction(self) -> None:
        g = Geometry(x=10, y=20, width=100, height=50)
        assert g.x == 10
        assert g.y == 20
        assert g.width == 100
        assert g.height == 50


class TestLayoutResult:
    def test_construction(self) -> None:
        tree = TopologyTree(
            root=HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER)
        )
        result = LayoutResult(
            tree=tree,
            canvas=Geometry(x=0, y=0, width=1920, height=1080),
            icon_size=48,
            scale=1.0,
        )
        assert result.icon_size == 48
        assert result.canvas.width == 1920


class TestHierarchyNodeWithGeometry:
    def test_geometry_assignable(self) -> None:
        n = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER)
        n.geometry = Geometry(x=10, y=20, width=100, height=50)
        assert n.geometry is not None
        assert n.geometry.x == 10
