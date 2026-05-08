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


class TestLinkVisualStructured:
    def test_default_metric_fields_are_none_and_template_empty(self) -> None:
        visual = LinkVisual(label_text="hi", style="solid")
        assert visual.in_metric is None
        assert visual.out_metric is None
        assert visual.metric_template == ""

    def test_metric_template_set_explicitly(self) -> None:
        from zabbix_automap.contracts.topology import ItemRef

        in_ref = ItemRef(item_id="1", technical_host="h1", key="net.if.in[eth0]")
        out_ref = ItemRef(item_id="2", technical_host="h1", key="net.if.out[eth0]")
        visual = LinkVisual(
            label_text="",
            style="solid",
            in_metric=in_ref,
            out_metric=out_ref,
            metric_template="${in}\n${out}",
        )
        assert visual.in_metric == in_ref
        assert visual.out_metric == out_ref
        assert visual.metric_template == "${in}\n${out}"

    def test_label_text_only_no_template(self) -> None:
        visual = LinkVisual(label_text="literal label", style="dashed")
        assert visual.label_text == "literal label"
        assert visual.metric_template == ""
        assert visual.in_metric is None
        assert visual.out_metric is None

    def test_link_visual_is_frozen(self) -> None:
        from dataclasses import FrozenInstanceError

        visual = LinkVisual(label_text="x", style="solid")
        try:
            type(visual).__setattr__(visual, "label_text", "y")
        except FrozenInstanceError:
            return
        raise AssertionError("LinkVisual must be frozen")


class TestRendererCapabilitiesFontMetrics:
    def test_font_fields_have_documented_defaults(self) -> None:
        caps = RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
        )
        assert caps.font_char_px == 6
        assert caps.label_below_icon_px == 64
        assert caps.container_label_px == 20


def test_element_visual_default_4state_fields_are_none() -> None:
    v = ElementVisual(icon_id="Server", label_text="x")
    assert v.icon_off is None
    assert v.icon_disabled is None
    assert v.icon_maintenance is None


def test_element_visual_4state_overrides_set() -> None:
    v = ElementVisual(
        icon_id="Server",
        label_text="x",
        icon_off="Server_off",
        icon_disabled="Server_disabled",
        icon_maintenance="Server_maintenance",
    )
    assert v.icon_off == "Server_off"
    assert v.icon_disabled == "Server_disabled"
    assert v.icon_maintenance == "Server_maintenance"


def test_element_visual_carries_optional_metric_fields() -> None:
    from zabbix_automap.contracts import ElementVisual, ItemRef

    in_ref = ItemRef(item_id="11", technical_host="vm-mos-00-00", key="net.if.in[eth0]")
    out_ref = ItemRef(item_id="12", technical_host="vm-mos-00-00", key="net.if.out[eth0]")

    visual = ElementVisual(
        icon_id="Server",
        label_text="vm-mos-00-00\n10.0.0.10",
        in_metric=in_ref,
        out_metric=out_ref,
        metric_template="↑${in}\n↓${out}",
    )

    assert visual.in_metric is in_ref
    assert visual.out_metric is out_ref
    assert visual.metric_template == "↑${in}\n↓${out}"


def test_element_visual_metric_fields_default_to_none_and_empty() -> None:
    from zabbix_automap.contracts import ElementVisual

    visual = ElementVisual(icon_id="Server", label_text="x")

    assert visual.in_metric is None
    assert visual.out_metric is None
    assert visual.metric_template == ""


def test_element_visual_default_label_location() -> None:
    """Default -1 lets Zabbix auto-place the label (existing behavior)."""
    v = ElementVisual(icon_id="X", label_text="t")
    assert v.label_location == -1


def test_element_visual_explicit_label_location_bottom() -> None:
    v = ElementVisual(icon_id="X", label_text="t", label_location=0)
    assert v.label_location == 0
