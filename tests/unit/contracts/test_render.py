from __future__ import annotations

from zabbix_automap.contracts.layout import Geometry, LayoutResult
from zabbix_automap.contracts.render import (
    CleanupReport,
    ElementVisual,
    LinkVisual,
    MapDescriptor,
    RenderedMap,
    RendererCapabilities,
    RenderPlan,
)
from zabbix_automap.contracts.topology import HierarchyNode, NodeType, TopologyTree


class TestElementVisual:
    def test_construction(self) -> None:
        v = ElementVisual(
            icon_id="server-48",
            label_text="host-mos-01\n10.0.0.1",
            background_color=None,
            border_color=None,
        )
        assert v.icon_id == "server-48"
        assert v.background_color is None


class TestLinkVisual:
    def test_construction(self) -> None:
        v = LinkVisual(label_text="↑10Mbps ↓5Mbps", style="solid")
        assert v.style == "solid"


class TestMapDescriptor:
    def test_construction(self) -> None:
        d = MapDescriptor(
            name="automap-russia-moscow",
            dimensions=Geometry(x=0, y=0, width=1920, height=1080),
            automap_marker="[automap-managed]",
        )
        assert d.name == "automap-russia-moscow"
        assert d.automap_marker == "[automap-managed]"


class TestRenderPlan:
    def test_construction_with_defaults(self) -> None:
        tree = TopologyTree(
            root=HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER)
        )
        layout = LayoutResult(
            tree=tree,
            canvas=Geometry(x=0, y=0, width=1920, height=1080),
            icon_size=48,
            scale=1.0,
        )
        plan = RenderPlan(
            descriptor=MapDescriptor(
                name="automap-test",
                dimensions=Geometry(x=0, y=0, width=1920, height=1080),
                automap_marker="[automap-managed]",
            ),
            layout=layout,
        )
        assert plan.descriptor.name == "automap-test"
        assert plan.element_visuals == {}
        assert plan.link_visuals == {}


class TestRendererCapabilities:
    def test_construction(self) -> None:
        c = RendererCapabilities(
            supports_nested_maps=True,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
        )
        assert c.supports_nested_maps is True
        assert c.max_elements_per_map == 500


class TestRenderedMap:
    def test_construction(self) -> None:
        rm = RenderedMap(target_id="42", name="automap-test", url="http://zabbix/maps/42")
        assert rm.target_id == "42"

    def test_url_optional(self) -> None:
        rm = RenderedMap(target_id="1", name="t")
        assert rm.url is None


class TestCleanupReport:
    def test_default_empty(self) -> None:
        r = CleanupReport(removed_maps=[], skipped_maps=[], errors=[])
        assert r.removed_maps == []
