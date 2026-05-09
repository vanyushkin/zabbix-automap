"""Unit tests for ZabbixSysmapRenderer behavior that doesn't require live Zabbix.

The full API contract is verified in tests/integration/test_zabbix_renderer.py.
Unit tests here cover input validation, payload translation, and capabilities
reporting.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from tests.fixtures.enriched_hosts import build_enriched
from zabbix_automap.contracts import (
    ElementVisual,
    Geometry,
    HierarchyNode,
    ItemRef,
    LayoutResult,
    LinkVisual,
    MapDescriptor,
    NodeMetadata,
    NodeType,
    RenderPlan,
    TopologyTree,
)
from zabbix_automap.renderers.base import MapRenderer
from zabbix_automap.renderers.zabbix_sysmap import (
    SELEM_HOST,
    SELEM_IMAGE,
    SHAPE_RECT,
    RenderError,
    ZabbixSysmapRenderer,
)

# ─── helpers ──────────────────────────────────────────────────────────────────


def _zapi_with_image(image_id: str = "55") -> MagicMock:
    """A MagicMock ZabbixAPI that returns a single image for image.get.

    The image is registered under both the bare name ``Server`` and the
    sized form ``Server_(48)`` / ``Cloud`` / ``Router`` so the prefetch
    index covers the icon names used in tests below.
    """
    zapi = MagicMock()
    zapi.image.get.return_value = [
        {"imageid": image_id, "name": "Server"},
        {"imageid": image_id, "name": "Server_(48)"},
        {"imageid": image_id, "name": "Server_(24)"},
        {"imageid": image_id, "name": "Cloud"},
        {"imageid": image_id, "name": "Cloud_(48)"},
        {"imageid": image_id, "name": "Router"},
        {"imageid": image_id, "name": "Router_(48)"},
    ]
    zapi.map.get.return_value = []
    zapi.map.create.return_value = {"sysmapids": ["1"]}
    return zapi


def _root_only_plan(name: str = "automap-empty") -> RenderPlan:
    tree = TopologyTree(
        root=HierarchyNode(
            id="root",
            label="root",
            node_type=NodeType.CONTAINER,
            geometry=Geometry(x=0, y=0, width=400, height=300),
        )
    )
    layout = LayoutResult(
        tree=tree,
        canvas=Geometry(x=0, y=0, width=400, height=300),
        icon_size=48,
        scale=1.0,
    )
    return RenderPlan(
        descriptor=MapDescriptor(
            name=name,
            dimensions=Geometry(x=0, y=0, width=400, height=300),
            automap_marker="[automap-managed]",
        ),
        layout=layout,
    )


def _plan_with(
    *,
    children: list[HierarchyNode],
    element_visuals: dict[str, ElementVisual] | None = None,
    link_visuals: dict[tuple[str, str], LinkVisual] | None = None,
    canvas_w: int = 400,
    canvas_h: int = 300,
    scale: float = 1.0,
    icon_size: int = 48,
    name: str = "automap-test",
) -> RenderPlan:
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=children,
        geometry=Geometry(x=0, y=0, width=canvas_w, height=canvas_h),
    )
    tree = TopologyTree(root=root)
    layout = LayoutResult(
        tree=tree,
        canvas=Geometry(x=0, y=0, width=canvas_w, height=canvas_h),
        icon_size=icon_size,
        scale=scale,
    )
    return RenderPlan(
        descriptor=MapDescriptor(
            name=name,
            dimensions=Geometry(x=0, y=0, width=canvas_w, height=canvas_h),
            automap_marker="[automap-managed]",
        ),
        layout=layout,
        element_visuals=element_visuals or {},
        link_visuals=link_visuals or {},
    )


def _host_node(
    *,
    node_id: str,
    host_id: str = "10",
    label: str = "h",
    node_type: NodeType = NodeType.HOST,
    geometry: Geometry | None = None,
) -> HierarchyNode:
    enriched = build_enriched(host_id=host_id, technical_name=label)
    return HierarchyNode(
        id=node_id,
        label=label,
        node_type=node_type,
        metadata=NodeMetadata(host=enriched),
        geometry=geometry or Geometry(x=10, y=20, width=48, height=48),
    )


def _capture_payload(zapi: MagicMock) -> dict[str, Any]:
    """Pull the payload that the renderer passed to map.create."""
    assert zapi.map.create.call_count == 1, "expected exactly one map.create call"
    args, _kwargs = zapi.map.create.call_args
    payload: dict[str, Any] = args[0]
    return payload


# ─── existing tests (preserved) ───────────────────────────────────────────────


def test_implements_protocol() -> None:
    zapi = MagicMock()
    renderer = ZabbixSysmapRenderer(zapi=zapi)
    assert isinstance(renderer, MapRenderer)


def test_render_rejects_name_without_prefix() -> None:
    zapi = MagicMock()
    renderer = ZabbixSysmapRenderer(zapi=zapi, automap_name_prefix="automap-")

    with pytest.raises(RenderError, match="must start with prefix"):
        renderer.render(_root_only_plan("user-named-map"))

    zapi.map.create.assert_not_called()
    zapi.map.update.assert_not_called()


def test_render_with_correct_prefix_proceeds() -> None:
    zapi = _zapi_with_image()
    zapi.map.create.return_value = {"sysmapids": ["42"]}
    renderer = ZabbixSysmapRenderer(zapi=zapi, automap_name_prefix="automap-")

    result = renderer.render(_root_only_plan("automap-test"))

    assert result.target_id == "42"
    zapi.map.create.assert_called_once()


def test_render_existing_map_updates_in_place() -> None:
    zapi = _zapi_with_image()
    zapi.map.get.return_value = [{"sysmapid": "99"}]
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    result = renderer.render(_root_only_plan("automap-existing"))

    assert result.target_id == "99"
    zapi.map.create.assert_not_called()
    zapi.map.update.assert_called_once()


def test_capabilities_declares_zabbix_features() -> None:
    zapi = MagicMock()
    renderer = ZabbixSysmapRenderer(zapi=zapi)
    caps = renderer.capabilities()
    assert caps.supports_nested_maps is False
    assert caps.supports_macros_in_labels is True
    assert caps.max_elements_per_map == 500
    assert caps.font_char_px == 6
    assert caps.label_below_icon_px == 64
    assert caps.container_label_px == 24


# ─── _build_payload: empty + structural cases ────────────────────────────────


def test_empty_tree_yields_empty_payload() -> None:
    zapi = _zapi_with_image()
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    renderer.render(_root_only_plan())

    payload = _capture_payload(zapi)
    assert payload["selements"] == []
    assert payload["links"] == []
    assert payload["shapes"] == []
    assert payload["description"] == "[automap-managed]"


def test_root_node_is_never_emitted() -> None:
    """The synthetic root container must not appear in shapes or selements."""
    zapi = _zapi_with_image()
    renderer = ZabbixSysmapRenderer(zapi=zapi)
    renderer.render(_root_only_plan())

    payload = _capture_payload(zapi)
    assert all(s.get("text") != "root" for s in payload["shapes"])
    assert all(s.get("label") != "root" for s in payload["selements"])


# ─── _build_payload: hosts ────────────────────────────────────────────────────


def test_single_host_becomes_one_selem_no_links_no_shapes() -> None:
    zapi = _zapi_with_image(image_id="77")
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    host = _host_node(
        node_id="h1",
        host_id="123",
        label="vm-01",
        geometry=Geometry(x=10, y=20, width=48, height=48),
    )
    plan = _plan_with(
        children=[host],
        element_visuals={"h1": ElementVisual(icon_id="Server", label_text="vm-01\n10.0.0.1")},
    )
    renderer.render(plan)

    payload = _capture_payload(zapi)
    assert payload["shapes"] == []
    assert payload["links"] == []
    assert len(payload["selements"]) == 1

    selem = payload["selements"][0]
    assert selem["elementtype"] == SELEM_HOST
    assert selem["iconid_off"] == "77"
    assert selem["label"] == "vm-01\n10.0.0.1"
    assert selem["x"] == 10
    assert selem["y"] == 20
    assert selem["elements"] == [{"hostid": "123"}]


def test_host_without_visual_raises_render_error() -> None:
    """No element_visual entry for a leaf is a RenderPolicy contract violation."""
    zapi = _zapi_with_image()
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    host = _host_node(node_id="h1")  # no visual provided
    plan = _plan_with(children=[host])

    with pytest.raises(RenderError, match="did not populate visual"):
        renderer.render(plan)


def test_node_without_geometry_is_skipped() -> None:
    """A leaf with no geometry computed cannot be rendered."""
    zapi = _zapi_with_image()
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    enriched = build_enriched(host_id="1", technical_name="ungeo")
    host = HierarchyNode(
        id="h1",
        label="ungeo",
        node_type=NodeType.HOST,
        metadata=NodeMetadata(host=enriched),
        geometry=None,
    )
    plan = _plan_with(
        children=[host],
        element_visuals={"h1": ElementVisual(icon_id="Server", label_text="ungeo")},
    )
    renderer.render(plan)

    payload = _capture_payload(zapi)
    assert payload["selements"] == []


# ─── _build_payload: containers (shapes) ─────────────────────────────────────


def test_container_with_host_yields_one_shape_and_one_selem() -> None:
    zapi = _zapi_with_image()
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    host = _host_node(node_id="h1", geometry=Geometry(x=20, y=30, width=48, height=48))
    container = HierarchyNode(
        id="city:msk",
        label="Moscow",
        node_type=NodeType.CONTAINER,
        children=[host],
        geometry=Geometry(x=10, y=10, width=200, height=150),
    )
    plan = _plan_with(
        children=[container],
        element_visuals={
            "city:msk": ElementVisual(
                icon_id="",
                label_text="Moscow",
                background_color="EAF4FF",
                border_color="5A8AC6",
            ),
            "h1": ElementVisual(icon_id="Server", label_text="h\n10.0.0.1"),
        },
    )
    renderer.render(plan)

    payload = _capture_payload(zapi)
    assert len(payload["shapes"]) == 1
    shape = payload["shapes"][0]
    assert shape["type"] == SHAPE_RECT
    assert shape["text"] == "Moscow"
    assert shape["background_color"] == "EAF4FF"
    assert shape["border_color"] == "5A8AC6"
    assert shape["x"] == 10
    assert shape["width"] == 200

    assert len(payload["selements"]) == 1
    assert payload["selements"][0]["elementtype"] == SELEM_HOST


def test_container_without_visual_falls_back_to_default_colors() -> None:
    zapi = _zapi_with_image()
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    container = HierarchyNode(
        id="grp",
        label="Some Group",
        node_type=NodeType.CONTAINER,
        children=[],
        geometry=Geometry(x=0, y=0, width=100, height=80),
    )
    plan = _plan_with(children=[container])  # no visuals
    renderer.render(plan)

    payload = _capture_payload(zapi)
    assert len(payload["shapes"]) == 1
    shape = payload["shapes"][0]
    assert shape["background_color"] == "EAF4FF"
    assert shape["border_color"] == "5A8AC6"
    assert shape["text"] == "Some Group"


# ─── _build_payload: links ───────────────────────────────────────────────────


def test_two_hosts_with_link_emit_link_payload() -> None:
    zapi = _zapi_with_image()
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    h1 = _host_node(node_id="h1", host_id="1")
    h2 = _host_node(node_id="h2", host_id="2", geometry=Geometry(x=100, y=100, width=48, height=48))
    plan = _plan_with(
        children=[h1, h2],
        element_visuals={
            "h1": ElementVisual(icon_id="Server", label_text="h1"),
            "h2": ElementVisual(icon_id="Server", label_text="h2"),
        },
        link_visuals={("h1", "h2"): LinkVisual(label_text="↑1Mbps", style="solid")},
    )
    renderer.render(plan)

    payload = _capture_payload(zapi)
    assert len(payload["selements"]) == 2
    ids = {s["selementid"] for s in payload["selements"]}
    assert ids == {"1", "2"}

    assert len(payload["links"]) == 1
    link = payload["links"][0]
    assert link["selementid1"] in ids
    assert link["selementid2"] in ids
    assert link["selementid1"] != link["selementid2"]
    assert link["label"] == "↑1Mbps"


def test_link_to_missing_endpoint_is_dropped() -> None:
    """Link visuals referencing a node that didn't make it into selements are skipped."""
    zapi = _zapi_with_image()
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    h1 = _host_node(node_id="h1")
    plan = _plan_with(
        children=[h1],
        element_visuals={"h1": ElementVisual(icon_id="Server", label_text="h1")},
        link_visuals={("h1", "ghost"): LinkVisual(label_text="x", style="solid")},
    )
    renderer.render(plan)

    payload = _capture_payload(zapi)
    assert payload["links"] == []


# ─── _build_payload: special node types ──────────────────────────────────────


def test_internet_node_emits_image_elementtype() -> None:
    zapi = _zapi_with_image()
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    cloud = HierarchyNode(
        id="net:internet",
        label="Internet",
        node_type=NodeType.INTERNET,
        geometry=Geometry(x=5, y=5, width=48, height=48),
    )
    plan = _plan_with(
        children=[cloud],
        element_visuals={"net:internet": ElementVisual(icon_id="Cloud", label_text="Internet")},
    )
    renderer.render(plan)

    payload = _capture_payload(zapi)
    assert len(payload["selements"]) == 1
    selem = payload["selements"][0]
    assert selem["elementtype"] == SELEM_IMAGE
    assert selem["elements"] == []


def test_localnet_node_emits_image_elementtype() -> None:
    zapi = _zapi_with_image()
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    local = HierarchyNode(
        id="net:lan",
        label="LAN\n10.1.0.0/24",
        node_type=NodeType.LOCALNET,
        geometry=Geometry(x=5, y=5, width=48, height=48),
    )
    plan = _plan_with(
        children=[local],
        element_visuals={"net:lan": ElementVisual(icon_id="Cloud", label_text="LAN\n10.1.0.0/24")},
    )
    renderer.render(plan)

    selem = _capture_payload(zapi)["selements"][0]
    assert selem["elementtype"] == SELEM_IMAGE


def test_reference_with_host_renders_as_host_element() -> None:
    """REFERENCE nodes carry metadata.host from their source — render as SELEM_HOST."""
    zapi = _zapi_with_image()
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    enriched = build_enriched(host_id="42", technical_name="orig")
    ref = HierarchyNode(
        id="ref:orig@grp",
        label="orig",
        node_type=NodeType.REFERENCE,
        metadata=NodeMetadata(host=enriched, source_node_id="orig"),
        geometry=Geometry(x=5, y=5, width=48, height=48),
    )
    plan = _plan_with(
        children=[ref],
        element_visuals={"ref:orig@grp": ElementVisual(icon_id="Router", label_text="orig")},
    )
    renderer.render(plan)

    selem = _capture_payload(zapi)["selements"][0]
    assert selem["elementtype"] == SELEM_HOST
    assert selem["elements"] == [{"hostid": "42"}]


def test_reference_without_host_falls_back_to_image() -> None:
    zapi = _zapi_with_image()
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    ref = HierarchyNode(
        id="ref:phantom",
        label="?",
        node_type=NodeType.REFERENCE,
        metadata=NodeMetadata(host=None, source_node_id="phantom"),
        geometry=Geometry(x=0, y=0, width=48, height=48),
    )
    plan = _plan_with(
        children=[ref],
        element_visuals={"ref:phantom": ElementVisual(icon_id="Router", label_text="?")},
    )
    renderer.render(plan)

    selem = _capture_payload(zapi)["selements"][0]
    assert selem["elementtype"] == SELEM_IMAGE


# ─── _build_payload: scaling ─────────────────────────────────────────────────


def test_scaling_is_applied_to_coordinates() -> None:
    zapi = _zapi_with_image()
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    host = _host_node(node_id="h1", geometry=Geometry(x=100, y=200, width=48, height=48))
    container = HierarchyNode(
        id="grp",
        label="grp",
        node_type=NodeType.CONTAINER,
        children=[host],
        geometry=Geometry(x=50, y=50, width=300, height=400),
    )
    plan = _plan_with(
        children=[container],
        element_visuals={
            "grp": ElementVisual(icon_id="", label_text="grp"),
            "h1": ElementVisual(icon_id="Server", label_text="h"),
        },
        scale=0.5,
    )
    renderer.render(plan)

    payload = _capture_payload(zapi)
    # Origin is root.geometry = (0, 0); host (100, 200) at scale 0.5 → (50, 100).
    assert payload["selements"][0]["x"] == 50
    assert payload["selements"][0]["y"] == 100
    # Container geometry (50, 50, 300x400) at scale 0.5 → (25, 25, 150x200).
    shape = payload["shapes"][0]
    assert shape["x"] == 25
    assert shape["y"] == 25
    assert shape["width"] == 150
    assert shape["height"] == 200


# ─── _resolve_icon ───────────────────────────────────────────────────────────


def test_icon_resolution_uses_sized_form_first() -> None:
    """Renderer prefers 'Server_(48)' over bare 'Server' from the prefetched index."""
    zapi = MagicMock()
    zapi.image.get.return_value = [
        {"imageid": "100", "name": "Server"},
        {"imageid": "200", "name": "Server_(48)"},
    ]
    zapi.map.get.return_value = []
    zapi.map.create.return_value = {"sysmapids": ["1"]}
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    host = _host_node(node_id="h1", geometry=Geometry(x=0, y=0, width=48, height=48))
    plan = _plan_with(
        children=[host],
        element_visuals={"h1": ElementVisual(icon_id="Server", label_text="h")},
        icon_size=48,
    )
    renderer.render(plan)

    payload = _capture_payload(zapi)
    assert payload["selements"][0]["iconid_off"] == "200"


def test_icon_resolution_falls_back_to_bare_name_when_sized_missing() -> None:
    zapi = MagicMock()
    # Only the bare name is in the icon library.
    zapi.image.get.return_value = [{"imageid": "300", "name": "Server"}]
    zapi.map.get.return_value = []
    zapi.map.create.return_value = {"sysmapids": ["1"]}
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    host = _host_node(node_id="h1", geometry=Geometry(x=0, y=0, width=48, height=48))
    plan = _plan_with(
        children=[host],
        element_visuals={"h1": ElementVisual(icon_id="Server", label_text="h")},
    )
    renderer.render(plan)

    payload = _capture_payload(zapi)
    assert payload["selements"][0]["iconid_off"] == "300"


def test_icon_resolution_uses_hardcoded_fallback_when_image_missing() -> None:
    zapi = MagicMock()
    zapi.image.get.return_value = []  # neither sized nor bare exists
    zapi.map.get.return_value = []
    zapi.map.create.return_value = {"sysmapids": ["1"]}
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    host = _host_node(node_id="h1", geometry=Geometry(x=0, y=0, width=48, height=48))
    plan = _plan_with(
        children=[host],
        element_visuals={"h1": ElementVisual(icon_id="MissingIcon", label_text="h")},
    )
    renderer.render(plan)

    payload = _capture_payload(zapi)
    assert payload["selements"][0]["iconid_off"] == "149"


def test_icon_resolution_caches_repeat_lookups() -> None:
    zapi = _zapi_with_image(image_id="77")
    renderer = ZabbixSysmapRenderer(zapi=zapi)
    initial_calls = zapi.image.get.call_count  # 1 for prefetch

    h1 = _host_node(node_id="h1", host_id="1", geometry=Geometry(x=0, y=0, width=48, height=48))
    h2 = _host_node(node_id="h2", host_id="2", geometry=Geometry(x=60, y=0, width=48, height=48))
    plan = _plan_with(
        children=[h1, h2],
        element_visuals={
            "h1": ElementVisual(icon_id="Server", label_text="h1"),
            "h2": ElementVisual(icon_id="Server", label_text="h2"),
        },
    )
    renderer.render(plan)

    # Prefetch happens once at construction; icon resolution during render
    # does not re-hit the API. The waypoint-image ensure step issues one
    # image.get per WAYPOINT_SIZES variant; the role-icons ensure step issues
    # one bulk image.get; an extra prefetch refreshes ``_image_index`` so
    # newly-uploaded waypoint / role icons surface on the very first
    # render() without falling back to the stock Server icon.
    from zabbix_automap.renderers._assets import WAYPOINT_SIZES

    first_render_extra = len(WAYPOINT_SIZES) + 1 + 1  # ensures + post-ensure refresh
    assert zapi.image.get.call_count == initial_calls + first_render_extra
    # Re-rendering does not re-issue any ensure-related calls (cached).
    renderer.render(plan)
    assert zapi.image.get.call_count == initial_calls + first_render_extra


def test_dimensions_propagated_to_payload() -> None:
    zapi = _zapi_with_image()
    renderer = ZabbixSysmapRenderer(zapi=zapi)
    plan = _plan_with(children=[], canvas_w=1024, canvas_h=768)
    renderer.render(plan)

    payload = _capture_payload(zapi)
    assert payload["width"] == 1024
    assert payload["height"] == 768
    assert payload["name"] == "automap-test"


class TestRenderLinkLabel:
    def test_metric_template_substitutes_zabbix_macros(self) -> None:
        in_ref = ItemRef(item_id="1", technical_host="h1", key="net.if.in[eth0]")
        out_ref = ItemRef(item_id="2", technical_host="h1", key="net.if.out[eth0]")
        visual = LinkVisual(
            label_text="",
            style="solid",
            in_metric=in_ref,
            out_metric=out_ref,
            metric_template="${in}\n${out}",
        )
        label = ZabbixSysmapRenderer._link_label(visual)
        assert "{?last(/h1/net.if.in[eth0])}" in label
        assert "{?last(/h1/net.if.out[eth0])}" in label
        assert "\n" in label

    def test_literal_label_when_no_metric_template(self) -> None:
        visual = LinkVisual(label_text="my label", style="solid")
        assert ZabbixSysmapRenderer._link_label(visual) == "my label"

    def test_metric_template_falls_back_to_label_text_when_a_ref_missing(self) -> None:
        """If either in_metric or out_metric is None, the metric portion is
        skipped and only the static label_text is rendered. Mirrors
        :meth:`_element_label` so per-link label_override never gets silently
        replaced by a half-resolved macro string."""
        in_ref = ItemRef(item_id="1", technical_host="h1", key="net.if.in[eth0]")
        visual = LinkVisual(
            label_text="10.0.0.50",
            style="solid",
            in_metric=in_ref,
            out_metric=None,
            metric_template="${in}\n${out}",
        )
        assert ZabbixSysmapRenderer._link_label(visual) == "10.0.0.50"

    def test_metric_template_concatenates_with_label_text(self) -> None:
        """Both refs + non-empty label_text → "label\\nmetric_part" (concat).
        This is the VPN-link case: label_text is the server's private IP and
        metric_template carries throughput macros."""
        in_ref = ItemRef(item_id="1", technical_host="h1", key="net.if.in[tun0]")
        out_ref = ItemRef(item_id="2", technical_host="h1", key="net.if.out[tun0]")
        visual = LinkVisual(
            label_text="10.0.0.50",
            style="dashed",
            in_metric=in_ref,
            out_metric=out_ref,
            metric_template="↑${in}\n↓${out}",
        )
        label = ZabbixSysmapRenderer._link_label(visual)
        assert label.startswith("10.0.0.50\n")
        assert "{?last(/h1/net.if.in[tun0])}" in label
        assert "{?last(/h1/net.if.out[tun0])}" in label


class TestNoSkippedLeaf:
    def test_every_leaf_in_plan_emits_a_selement(self) -> None:
        """When RenderPolicy populates element_visuals for every non-root
        node, the renderer must emit a selement for every leaf."""
        leaf1 = HierarchyNode(
            id="h1",
            label="h1",
            node_type=NodeType.HOST,
            geometry=Geometry(x=0, y=0, width=24, height=24),
        )
        leaf2 = HierarchyNode(
            id="h2",
            label="h2",
            node_type=NodeType.HOST,
            geometry=Geometry(x=40, y=0, width=24, height=24),
        )
        root = HierarchyNode(
            id="root",
            label="r",
            node_type=NodeType.CONTAINER,
            children=[leaf1, leaf2],
            geometry=Geometry(x=0, y=0, width=200, height=80),
        )
        plan = RenderPlan(
            descriptor=MapDescriptor(
                name="automap-test",
                dimensions=Geometry(x=0, y=0, width=200, height=80),
                automap_marker="[automap-managed]",
            ),
            layout=LayoutResult(
                tree=TopologyTree(root=root),
                canvas=Geometry(x=0, y=0, width=200, height=80),
                icon_size=24,
                scale=1.0,
            ),
            element_visuals={
                "h1": ElementVisual(icon_id="Server", label_text="h1"),
                "h2": ElementVisual(icon_id="Server", label_text="h2"),
            },
            link_visuals={},
        )

        zapi = MagicMock()
        zapi.image.get.return_value = [
            {"imageid": "999", "name": "Server"},
            {"imageid": "888", "name": "Server_(24)"},
        ]
        renderer = ZabbixSysmapRenderer(zapi=zapi)
        selements, _, _ = renderer._build_payload(plan)
        assert len(selements) == 2

    def test_missing_visual_for_leaf_raises_render_error(self) -> None:
        """If a leaf's id is missing from element_visuals, the renderer must
        fail loud — RenderPolicy contract violation, not a silent skip."""
        leaf = HierarchyNode(
            id="h1",
            label="h1",
            node_type=NodeType.HOST,
            geometry=Geometry(x=0, y=0, width=24, height=24),
        )
        root = HierarchyNode(
            id="root",
            label="r",
            node_type=NodeType.CONTAINER,
            children=[leaf],
            geometry=Geometry(x=0, y=0, width=200, height=80),
        )
        plan = RenderPlan(
            descriptor=MapDescriptor(
                name="automap-test",
                dimensions=Geometry(x=0, y=0, width=200, height=80),
                automap_marker="[automap-managed]",
            ),
            layout=LayoutResult(
                tree=TopologyTree(root=root),
                canvas=Geometry(x=0, y=0, width=200, height=80),
                icon_size=24,
                scale=1.0,
            ),
            element_visuals={},  # deliberately empty
            link_visuals={},
        )

        zapi = MagicMock()
        zapi.image.get.return_value = []
        renderer = ZabbixSysmapRenderer(zapi=zapi)
        with pytest.raises(RenderError, match="did not populate visual"):
            renderer._build_payload(plan)


class TestCleanupAndPredicate:
    def test_cleanup_requires_both_prefix_and_marker(self) -> None:
        zapi = MagicMock()
        zapi.image.get.return_value = []
        zapi.map.get.return_value = [
            {
                "sysmapid": "1",
                "name": "automap-foo",
                "description": "[automap-managed]",
            },  # both — DELETE
            {
                "sysmapid": "2",
                "name": "automap-bar",
                "description": "user-edited",
            },  # prefix only — SKIP
            {
                "sysmapid": "3",
                "name": "renamed-foo",
                "description": "[automap-managed]",
            },  # marker only — SKIP
            {
                "sysmapid": "4",
                "name": "user-foo",
                "description": "user-stuff",
            },  # neither — SKIP
        ]
        renderer = ZabbixSysmapRenderer(zapi=zapi)
        report = renderer.cleanup("[automap-managed]")
        assert report.removed_maps == ["automap-foo"]
        # Verify only one delete was issued.
        zapi.map.delete.assert_called_once_with("1")


class TestUpsertRace:
    def test_upsert_falls_through_to_create_when_map_vanishes(self) -> None:
        from zabbix_utils.exceptions import APIRequestError

        zapi = MagicMock()
        zapi.image.get.return_value = []
        zapi.map.get.return_value = [{"sysmapid": "42"}]
        zapi.map.update.side_effect = APIRequestError("Map with the given ID not found")
        zapi.map.create.return_value = {"sysmapids": ["43"]}
        renderer = ZabbixSysmapRenderer(zapi=zapi)
        result = renderer._upsert("automap-test", {"name": "automap-test"})
        assert result == "43"
        zapi.map.create.assert_called_once()

    def test_upsert_propagates_unrelated_errors(self) -> None:
        from zabbix_utils.exceptions import APIRequestError

        zapi = MagicMock()
        zapi.image.get.return_value = []
        zapi.map.get.return_value = [{"sysmapid": "42"}]
        zapi.map.update.side_effect = APIRequestError("invalid params")
        renderer = ZabbixSysmapRenderer(zapi=zapi)
        with pytest.raises(APIRequestError, match="invalid params"):
            renderer._upsert("automap-test", {"name": "automap-test"})


class TestImagePrefetch:
    def test_prefetch_runs_once_at_init(self) -> None:
        zapi = MagicMock()
        zapi.image.get.return_value = [
            {"imageid": "100", "name": "Server"},
            {"imageid": "101", "name": "Server_(48)"},
            {"imageid": "200", "name": "Router"},
        ]
        renderer = ZabbixSysmapRenderer(zapi=zapi)
        assert zapi.image.get.call_count == 1
        renderer._resolve_icon("Server", 48)
        renderer._resolve_icon("Router", 48)
        renderer._resolve_icon("Server", 48)
        assert zapi.image.get.call_count == 1

    def test_resolve_icon_uses_closest_sized_then_bare_then_fallback(self) -> None:
        from zabbix_automap.renderers.zabbix_sysmap import _ICON_FALLBACK_IMAGEID

        zapi = MagicMock()
        zapi.image.get.return_value = [
            {"imageid": "1", "name": "Server"},
            {"imageid": "2", "name": "Server_(48)"},
            {"imageid": "3", "name": "Router_(24)"},
        ]
        renderer = ZabbixSysmapRenderer(zapi=zapi)
        # Exact match: Server_(48) wins at requested size 48.
        assert renderer._resolve_icon("Server", 48) == "2"
        # Sized variants are preferred over bare names: Server_(48) also wins
        # at size 24 because closeness logic always prefers sized over bare.
        assert renderer._resolve_icon("Server", 24) == "2"
        # Icon absent entirely → fallback.
        assert renderer._resolve_icon("Missing", 48) == _ICON_FALLBACK_IMAGEID


def test_leaf_selement_label_includes_macro_substituted_metric_template() -> None:
    """When ElementVisual has in_metric/out_metric/metric_template, the
    rendered selement label gets the metric portion appended via
    Zabbix expression macros."""
    from unittest.mock import MagicMock

    from zabbix_automap.contracts import (
        ElementVisual,
        Geometry,
        HierarchyNode,
        ItemRef,
        NodeType,
    )
    from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

    zapi = MagicMock()
    zapi.image.get.return_value = [{"imageid": "1", "name": "Server_(48)"}]
    rndr = ZabbixSysmapRenderer(zapi=zapi)

    in_ref = ItemRef(item_id="11", technical_host="vm-x", key="net.if.in[eth0]")
    out_ref = ItemRef(item_id="12", technical_host="vm-x", key="net.if.out[eth0]")
    visual = ElementVisual(
        icon_id="Server",
        label_text="vm-x\n10.0.0.10",
        in_metric=in_ref,
        out_metric=out_ref,
        metric_template="↑${in}\n↓${out}",
    )
    node = HierarchyNode(id="host:1", label="vm-x", node_type=NodeType.HOST)
    geom = Geometry(x=0, y=0, width=48, height=48)

    selement = rndr._leaf_selement(
        selementid="1",
        node=node,
        geom=geom,
        visual=visual,
        ox=0,
        oy=0,
        scale=1.0,
        icon_size=48,
    )

    expected = "vm-x\n10.0.0.10\n↑{?last(/vm-x/net.if.in[eth0])}\n↓{?last(/vm-x/net.if.out[eth0])}"
    assert selement["label"] == expected


def test_leaf_selement_label_unchanged_when_no_metric_template() -> None:
    from unittest.mock import MagicMock

    from zabbix_automap.contracts import (
        ElementVisual,
        Geometry,
        HierarchyNode,
        NodeType,
    )
    from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

    zapi = MagicMock()
    zapi.image.get.return_value = [{"imageid": "1", "name": "Server_(48)"}]
    rndr = ZabbixSysmapRenderer(zapi=zapi)

    visual = ElementVisual(icon_id="Server", label_text="vm-x\n10.0.0.10")
    node = HierarchyNode(id="host:1", label="vm-x", node_type=NodeType.HOST)
    geom = Geometry(x=0, y=0, width=48, height=48)

    selement = rndr._leaf_selement(
        selementid="1",
        node=node,
        geom=geom,
        visual=visual,
        ox=0,
        oy=0,
        scale=1.0,
        icon_size=48,
    )

    assert selement["label"] == "vm-x\n10.0.0.10"


# ─── Task 11: waypoint image upload + label_location propagation ──────────────


def test_ensure_waypoint_image_creates_missing_sizes() -> None:
    """All five WAYPOINT_SIZES must trigger image.create when absent."""
    from zabbix_automap.renderers._assets import WAYPOINT_SIZES

    zapi = MagicMock()
    zapi.image.get.return_value = []
    renderer = ZabbixSysmapRenderer(
        zapi=zapi,
        automap_name_prefix="x",
        automap_description_marker="m",
    )
    renderer._ensure_waypoint_image()
    assert zapi.image.create.call_count == len(WAYPOINT_SIZES)


def test_ensure_waypoint_image_skips_existing_sizes() -> None:
    zapi = MagicMock()

    def _get_side_effect(**kwargs: Any) -> list[dict[str, str]]:
        name = kwargs.get("filter", {}).get("name")
        if name in ("Automap_Waypoint_(24)", "Automap_Waypoint_(48)"):
            return [{"imageid": "1"}]
        return []

    zapi.image.get.side_effect = _get_side_effect
    renderer = ZabbixSysmapRenderer(
        zapi=zapi,
        automap_name_prefix="x",
        automap_description_marker="m",
    )
    renderer._ensure_waypoint_image()
    assert zapi.image.create.call_count == 3  # 72, 96, 128


def test_label_location_propagates_to_selement() -> None:
    """ElementVisual.label_location is written into selement payload."""
    geom = Geometry(x=10, y=10, width=24, height=24)
    node = HierarchyNode(
        id="wp:1",
        label="",
        node_type=NodeType.WAYPOINT,
        geometry=geom,
    )
    visual = ElementVisual(
        icon_id="Automap_Waypoint",
        label_text="↑1Mbps\n↓2Mbps",
        label_location=0,
    )
    zapi = MagicMock()
    # Pre-seed the icon prefetch with a sized Automap_Waypoint variant so
    # _resolve_icon returns a real imageid instead of the fallback warning.
    zapi.image.get.return_value = [{"imageid": "img_1", "name": "Automap_Waypoint_(24)"}]
    renderer = ZabbixSysmapRenderer(
        zapi=zapi,
        automap_name_prefix="x",
        automap_description_marker="m",
    )
    sel = renderer._leaf_selement(
        selementid="1",
        node=node,
        geom=geom,
        visual=visual,
        ox=0,
        oy=0,
        scale=1.0,
        icon_size=24,
    )
    assert sel["label_location"] == 0


# ─── Task 4 (v1.7): _ensure_role_icons ───────────────────────────────────────


def test_ensure_role_icons_uploads_all_three_at_all_sizes() -> None:
    """Empty image.get → 3 icons × 5 sizes = 15 image.create calls."""
    zapi = MagicMock()
    zapi.image.get.return_value = []
    renderer = ZabbixSysmapRenderer(
        zapi=zapi,
        automap_name_prefix="x",
        automap_description_marker="m",
    )
    renderer._ensure_role_icons()
    assert zapi.image.create.call_count == 15


def test_ensure_role_icons_idempotent_on_second_call() -> None:
    """Calling _ensure_role_icons a second time on the same renderer is a no-op."""
    zapi = MagicMock()
    zapi.image.get.return_value = []
    renderer = ZabbixSysmapRenderer(
        zapi=zapi,
        automap_name_prefix="x",
        automap_description_marker="m",
    )
    renderer._ensure_role_icons()
    zapi.image.create.reset_mock()
    renderer._ensure_role_icons()  # second call — must not issue any creates
    zapi.image.create.assert_not_called()


def test_ensure_role_icons_skips_existing_names() -> None:
    """When some names already exist in Zabbix, only the missing ones are uploaded."""
    zapi = MagicMock()

    # _prefetch_images (called at construction) uses filter={"imagetype": 1};
    # _ensure_role_icons uses filter={"name": [...]} with output=["name"].
    # We differentiate via the kwargs so the prefetch gets valid dicts and the
    # role-icons check gets the two pre-existing names.
    def _image_get_side_effect(**kwargs: Any) -> list[dict[str, str]]:
        if kwargs.get("filter", {}).get("imagetype") == 1:
            return []  # clean prefetch index
        # role-icons bulk lookup: two names already exist
        return [
            {"name": "Automap_Proxy_(24)"},
            {"name": "Automap_Proxy_(48)"},
        ]

    zapi.image.get.side_effect = _image_get_side_effect
    renderer = ZabbixSysmapRenderer(
        zapi=zapi,
        automap_name_prefix="x",
        automap_description_marker="m",
    )
    renderer._ensure_role_icons()
    # 15 total - 2 already present = 13 creates
    assert zapi.image.create.call_count == 13


def test_multi_segment_polyline_yields_separate_link_records() -> None:
    """Each (source_id, target_id) entry in link_visuals becomes one Zabbix link.

    The EdgeRouter (Tasks 8-9) emits one link_visuals entry per polyline
    segment, so a 3-segment path renders as 3 distinct ``links`` records —
    each with its own endpoints, label, and drawtype.
    """
    zapi = _zapi_with_image()
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    h1 = _host_node(node_id="h1", host_id="1", geometry=Geometry(x=0, y=0, width=48, height=48))
    wp1 = HierarchyNode(
        id="wp1",
        label="",
        node_type=NodeType.WAYPOINT,
        geometry=Geometry(x=80, y=0, width=24, height=24),
    )
    wp2 = HierarchyNode(
        id="wp2",
        label="",
        node_type=NodeType.WAYPOINT,
        geometry=Geometry(x=160, y=0, width=24, height=24),
    )
    h2 = _host_node(node_id="h2", host_id="2", geometry=Geometry(x=240, y=0, width=48, height=48))
    plan = _plan_with(
        children=[h1, wp1, wp2, h2],
        element_visuals={
            "h1": ElementVisual(icon_id="Server", label_text="h1"),
            "wp1": ElementVisual(icon_id="Server", label_text="", label_location=0),
            "wp2": ElementVisual(icon_id="Server", label_text="", label_location=0),
            "h2": ElementVisual(icon_id="Server", label_text="h2"),
        },
        link_visuals={
            ("h1", "wp1"): LinkVisual(label_text="seg-1", style="solid"),
            ("wp1", "wp2"): LinkVisual(label_text="seg-2", style="solid"),
            ("wp2", "h2"): LinkVisual(label_text="seg-3", style="solid"),
        },
    )
    renderer.render(plan)

    payload = _capture_payload(zapi)
    assert len(payload["links"]) == 3
    labels = sorted(link["label"] for link in payload["links"])
    assert labels == ["seg-1", "seg-2", "seg-3"]
