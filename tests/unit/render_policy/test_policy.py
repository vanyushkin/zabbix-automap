"""Tests for RenderPolicy."""

from __future__ import annotations

from tests.fixtures.enriched_hosts import build_enriched
from zabbix_automap.config.render_policy import (
    LinkRule,
    LinkVisualSpec,
    RenderPolicyConfig,
)
from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    HostInterface,
    ItemRef,
    LabelPlacement,
    LayoutResult,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyLink,
    TopologyTree,
)
from zabbix_automap.render_policy.defaults import default_render_policy
from zabbix_automap.render_policy.policy import RenderPolicy

# Helpers --------------------------------------------------------------------


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=True,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=True,
        supports_explicit_layout=True,
    )


def _layout(tree: TopologyTree) -> LayoutResult:
    return LayoutResult(
        tree=tree,
        canvas=Geometry(x=0, y=0, width=1920, height=1080),
        icon_size=64,
        scale=1.0,
    )


def _root_only() -> HierarchyNode:
    return HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[],
    )


def _host_node(
    *,
    node_id: str = "host:1",
    display_name: str = "router-msk-01",
    ip: str = "10.0.0.5",
    role: str = "router",
    node_type: NodeType = NodeType.GATEWAY,
) -> HierarchyNode:
    enriched = build_enriched(
        host_id=node_id.split(":")[-1],
        technical_name=display_name,
        role=role,
    )
    # Replace the default interface with one that uses our IP / display name.
    facts = enriched.raw
    new_iface = HostInterface(name="agent", ip=ip, is_main=True)
    new_facts = type(facts)(
        source=facts.source,
        host_id=facts.host_id,
        technical_name=facts.technical_name,
        display_name=display_name,
        interfaces=[new_iface],
        inventory=facts.inventory,
        tags=facts.tags,
        macros=facts.macros,
        groups=facts.groups,
        items=facts.items,
    )
    enriched_with_iface = type(enriched)(
        raw=new_facts,
        location=enriched.location,
        city=enriched.city,
        role=enriched.role,
        segment=enriched.segment,
        clients=enriched.clients,
        networks=enriched.networks,
        peers=enriched.peers,
        extras=enriched.extras,
    )
    return HierarchyNode(
        id=node_id,
        label=display_name,
        node_type=node_type,
        metadata=NodeMetadata(host=enriched_with_iface),
    )


# Tests ----------------------------------------------------------------------


def test_empty_tree_yields_descriptor_with_marker() -> None:
    tree = TopologyTree(root=_root_only())
    layout = _layout(tree)
    policy = RenderPolicy(default_render_policy(), _caps())
    plan = policy.build_plan(layout, map_name="empty-map")
    assert plan.descriptor.name == "empty-map"
    assert plan.descriptor.automap_marker == "[automap-managed]"
    assert plan.descriptor.dimensions.width == 1920
    assert plan.element_visuals == {}
    assert plan.link_visuals == {}


def test_root_node_is_skipped_from_visuals() -> None:
    tree = TopologyTree(root=_root_only())
    layout = _layout(tree)
    policy = RenderPolicy(default_render_policy(), _caps())
    plan = policy.build_plan(layout, map_name="m")
    assert "root" not in plan.element_visuals


def test_host_node_label_is_name_plus_ip() -> None:
    host = _host_node(
        node_id="host:1",
        display_name="vm-01",
        ip="10.1.2.3",
        role="server",
        node_type=NodeType.HOST,
    )
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[host])
    tree = TopologyTree(root=root)
    plan = RenderPolicy(default_render_policy(), _caps()).build_plan(_layout(tree), "m")
    assert plan.element_visuals["host:1"].label_text == "vm-01\n10.1.2.3"


def test_gateway_gets_router_icon_via_node_type_mapping() -> None:
    gw = _host_node(
        node_id="gw:1",
        display_name="gw-01",
        ip="10.0.0.1",
        role="router",
        node_type=NodeType.GATEWAY,
    )
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[gw])
    tree = TopologyTree(root=root)
    plan = RenderPolicy(default_render_policy(), _caps()).build_plan(_layout(tree), "m")
    assert plan.element_visuals["gw:1"].icon_id == "Router"


def test_container_rule_applies_background_and_border() -> None:
    container = HierarchyNode(
        id="grp:moscow",
        label="Moscow",
        node_type=NodeType.CONTAINER,
        children=[],
    )
    root = HierarchyNode(
        id="root", label="root", node_type=NodeType.CONTAINER, children=[container]
    )
    tree = TopologyTree(root=root)
    plan = RenderPolicy(default_render_policy(), _caps()).build_plan(_layout(tree), "m")
    visual = plan.element_visuals["grp:moscow"]
    assert visual.background_color == "EAF4FF"
    assert visual.border_color == "5A8AC6"
    assert visual.label_text == "Moscow"


def test_internet_node_labelled_internet() -> None:
    inet = HierarchyNode(
        id="internet:0",
        label="some-other-label",
        node_type=NodeType.INTERNET,
        children=[],
        metadata=NodeMetadata(kind="internet_cloud"),
    )
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[inet])
    tree = TopologyTree(root=root)
    plan = RenderPolicy(default_render_policy(), _caps()).build_plan(_layout(tree), "m")
    visual = plan.element_visuals["internet:0"]
    assert visual.label_text == "Internet"
    assert visual.icon_id == "Cloud"


def test_localnet_subnet_substitution() -> None:
    lan = HierarchyNode(
        id="localnet:0",
        label="localnet\n192.168.1.0/24",
        node_type=NodeType.LOCALNET,
        children=[],
    )
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[lan])
    tree = TopologyTree(root=root)
    plan = RenderPolicy(default_render_policy(), _caps()).build_plan(_layout(tree), "m")
    # Default localnet rule template is "${label}", so we get the label as-is.
    assert plan.element_visuals["localnet:0"].label_text == "localnet\n192.168.1.0/24"


def test_link_line_placement_renders_speed_expression() -> None:
    src = _host_node(
        node_id="gw:1",
        display_name="gw-01",
        ip="10.0.0.1",
        role="router",
        node_type=NodeType.GATEWAY,
    )
    dst = HierarchyNode(
        id="internet:0",
        label="Internet",
        node_type=NodeType.INTERNET,
        children=[],
    )
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[src, dst])
    in_ref = ItemRef(item_id="111", technical_host="gw-01", key="net.if.in[eth0]")
    out_ref = ItemRef(item_id="222", technical_host="gw-01", key="net.if.out[eth0]")
    link = TopologyLink(
        source_id="gw:1",
        target_id="internet:0",
        lca_node_id="root",
        in_metric=in_ref,
        out_metric=out_ref,
        label_placement=LabelPlacement.LINK_LINE,
    )
    tree = TopologyTree(root=root, links=[link])
    plan = RenderPolicy(default_render_policy(), _caps()).build_plan(_layout(tree), "m")
    visual = plan.link_visuals[("gw:1", "internet:0")]
    # Backend-specific macros now materialise in the renderer, not RenderPolicy.
    assert visual.in_metric == in_ref
    assert visual.out_metric == out_ref
    assert visual.metric_template == "${in}\n${out}"
    assert visual.style == "solid"


def test_node_label_placement_yields_empty_link_label() -> None:
    src = _host_node(
        node_id="vm:1",
        display_name="vm-01",
        ip="10.1.2.3",
        role="vm",
        node_type=NodeType.HOST,
    )
    dst = HierarchyNode(id="lan:0", label="localnet", node_type=NodeType.LOCALNET, children=[])
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[src, dst])
    link = TopologyLink(
        source_id="vm:1",
        target_id="lan:0",
        lca_node_id="root",
        in_metric=None,
        out_metric=None,
        label_placement=LabelPlacement.NODE,
    )
    tree = TopologyTree(root=root, links=[link])
    plan = RenderPolicy(default_render_policy(), _caps()).build_plan(_layout(tree), "m")
    assert plan.link_visuals[("vm:1", "lan:0")].label_text == ""


def test_icon_resolution_falls_back_to_role_then_node_type_then_fallback() -> None:
    # Host with an unrecognized role → must fall back to by_node_type[HOST] = "Server".
    cfg = default_render_policy()
    policy = RenderPolicy(cfg, _caps())
    weird_host = _host_node(
        node_id="h:1",
        display_name="h",
        ip="10.0.0.1",
        role="not-a-known-role",
        node_type=NodeType.HOST,
    )
    root = HierarchyNode(
        id="root", label="root", node_type=NodeType.CONTAINER, children=[weird_host]
    )
    tree = TopologyTree(root=root)
    plan = policy.build_plan(_layout(tree), "m")
    # Falls back to NodeType.HOST mapping ("Server").
    assert plan.element_visuals["h:1"].icon_id == "Server"


def test_custom_automap_marker_propagated() -> None:
    cfg = default_render_policy()
    cfg.automap_marker = "[my-marker]"
    policy = RenderPolicy(cfg, _caps())
    tree = TopologyTree(root=_root_only())
    plan = policy.build_plan(_layout(tree), "m")
    assert plan.descriptor.automap_marker == "[my-marker]"


def test_link_visual_has_no_match_returns_default() -> None:
    # Build a policy with NO link rules, link should get default empty/solid.
    cfg = RenderPolicyConfig()
    src = HierarchyNode(id="a", label="a", node_type=NodeType.HOST, children=[])
    dst = HierarchyNode(id="b", label="b", node_type=NodeType.HOST, children=[])
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[src, dst])
    link = TopologyLink(
        source_id="a",
        target_id="b",
        lca_node_id="root",
        in_metric=None,
        out_metric=None,
        label_placement=LabelPlacement.NONE,
    )
    tree = TopologyTree(root=root, links=[link])
    plan = RenderPolicy(cfg, _caps()).build_plan(_layout(tree), "m")
    visual = plan.link_visuals[("a", "b")]
    assert visual.label_text == ""
    assert visual.style == "solid"


def test_link_with_missing_endpoint_is_skipped() -> None:
    src = HierarchyNode(id="a", label="a", node_type=NodeType.HOST, children=[])
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[src])
    # Link references a target that does not exist in the tree.
    link = TopologyLink(
        source_id="a",
        target_id="ghost",
        lca_node_id="root",
        in_metric=None,
        out_metric=None,
        label_placement=LabelPlacement.NONE,
    )
    tree = TopologyTree(root=root, links=[link])
    plan = RenderPolicy(default_render_policy(), _caps()).build_plan(_layout(tree), "m")
    assert plan.link_visuals == {}


class TestStructuredLinkVisual:
    def test_link_visual_carries_metrics_and_template(self) -> None:
        config = RenderPolicyConfig(
            link_rules=[
                LinkRule(
                    name="speed_link",
                    match_label_placement=LabelPlacement.LINK_LINE,
                    visual=LinkVisualSpec(
                        label_template="",
                        style="solid",
                        metric_template="${in}\n${out}",
                    ),
                )
            ]
        )
        caps = RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
        )
        policy = RenderPolicy(config, capabilities=caps)
        in_ref = ItemRef(item_id="1", technical_host="h1", key="net.if.in[eth0]")
        out_ref = ItemRef(item_id="2", technical_host="h1", key="net.if.out[eth0]")
        link = TopologyLink(
            source_id="a",
            target_id="b",
            lca_node_id="root",
            in_metric=in_ref,
            out_metric=out_ref,
            label_placement=LabelPlacement.LINK_LINE,
        )
        src = HierarchyNode(id="a", label="a", node_type=NodeType.HOST)
        tgt = HierarchyNode(id="b", label="b", node_type=NodeType.HOST)
        visual = policy._link_visual(link, src, tgt)
        assert visual.in_metric == in_ref
        assert visual.out_metric == out_ref
        assert visual.metric_template == "${in}\n${out}"
        assert visual.label_text == ""

    def test_link_visual_without_metrics_has_empty_template(self) -> None:
        caps = RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
        )
        policy = RenderPolicy(RenderPolicyConfig(), capabilities=caps)
        link = TopologyLink(
            source_id="a",
            target_id="b",
            lca_node_id="root",
            in_metric=None,
            out_metric=None,
            label_placement=LabelPlacement.NONE,
        )
        src = HierarchyNode(id="a", label="a", node_type=NodeType.HOST)
        tgt = HierarchyNode(id="b", label="b", node_type=NodeType.HOST)
        visual = policy._link_visual(link, src, tgt)
        assert visual.in_metric is None
        assert visual.out_metric is None
        assert visual.metric_template == ""


def test_element_visual_carries_metric_template_when_host_has_metrics() -> None:
    """A host node with metadata.host_metrics populated should produce an
    ElementVisual whose in_metric/out_metric/metric_template are non-empty."""
    from zabbix_automap.config.render_policy import RenderPolicyConfig
    from zabbix_automap.contracts import (
        Geometry,
        HierarchyNode,
        ItemRef,
        LayoutResult,
        NodeMetadata,
        NodeType,
        RendererCapabilities,
        TopologyTree,
    )
    from zabbix_automap.render_policy.policy import RenderPolicy

    in_ref = ItemRef(item_id="11", technical_host="vm-x", key="net.if.in[eth0]")
    out_ref = ItemRef(item_id="12", technical_host="vm-x", key="net.if.out[eth0]")
    vm = HierarchyNode(
        id="host:1",
        label="vm-x",
        node_type=NodeType.HOST,
        metadata=NodeMetadata(host_metrics={"in": in_ref, "out": out_ref}),
        geometry=Geometry(x=0, y=0, width=48, height=48),
    )
    root = HierarchyNode(
        id="root",
        label="r",
        node_type=NodeType.CONTAINER,
        geometry=Geometry(x=0, y=0, width=200, height=200),
    )
    root.children = [vm]
    layout = LayoutResult(
        tree=TopologyTree(root=root),
        canvas=Geometry(x=0, y=0, width=1920, height=1080),
        icon_size=48,
        scale=1.0,
    )
    caps = RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=True,
        supports_explicit_layout=True,
    )

    plan = RenderPolicy(RenderPolicyConfig(), capabilities=caps).build_plan(layout, "test")

    visual = plan.element_visuals["host:1"]
    assert visual.in_metric is in_ref
    assert visual.out_metric is out_ref
    assert visual.metric_template == "↑${in}\n↓${out}"


def test_element_visual_metric_fields_empty_when_no_host_metrics() -> None:
    """A host node without metadata.host_metrics keeps the historical
    label-only ElementVisual."""
    from zabbix_automap.config.render_policy import RenderPolicyConfig
    from zabbix_automap.contracts import (
        Geometry,
        HierarchyNode,
        LayoutResult,
        NodeType,
        RendererCapabilities,
        TopologyTree,
    )
    from zabbix_automap.render_policy.policy import RenderPolicy

    vm = HierarchyNode(
        id="host:1",
        label="vm-x",
        node_type=NodeType.HOST,
        geometry=Geometry(x=0, y=0, width=48, height=48),
    )
    root = HierarchyNode(
        id="root",
        label="r",
        node_type=NodeType.CONTAINER,
        geometry=Geometry(x=0, y=0, width=200, height=200),
    )
    root.children = [vm]
    layout = LayoutResult(
        tree=TopologyTree(root=root),
        canvas=Geometry(x=0, y=0, width=1920, height=1080),
        icon_size=48,
        scale=1.0,
    )
    caps = RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=True,
        supports_explicit_layout=True,
    )

    plan = RenderPolicy(RenderPolicyConfig(), capabilities=caps).build_plan(layout, "test")
    visual = plan.element_visuals["host:1"]
    assert visual.in_metric is None
    assert visual.out_metric is None
    assert visual.metric_template == ""


def test_link_visual_label_text_uses_label_override_when_set() -> None:
    """When TopologyLink.label_override is non-empty, LinkVisual.label_text
    is that string instead of the matched render rule's label_template."""
    from zabbix_automap.config.render_policy import RenderPolicyConfig
    from zabbix_automap.contracts import (
        Geometry,
        HierarchyNode,
        LayoutResult,
        NodeType,
        RendererCapabilities,
        TopologyLink,
        TopologyTree,
    )
    from zabbix_automap.render_policy.policy import RenderPolicy

    src = HierarchyNode(
        id="host:1",
        label="server",
        node_type=NodeType.HOST,
        geometry=Geometry(x=0, y=0, width=48, height=48),
    )
    cloud = HierarchyNode(
        id="localnet:x",
        label="ln",
        node_type=NodeType.LOCALNET,
        geometry=Geometry(x=100, y=0, width=48, height=48),
    )
    root = HierarchyNode(
        id="root",
        label="r",
        node_type=NodeType.CONTAINER,
        geometry=Geometry(x=0, y=0, width=300, height=300),
    )
    root.children = [src, cloud]
    tree = TopologyTree(
        root=root,
        links=[
            TopologyLink(
                source_id="host:1",
                target_id="localnet:x",
                lca_node_id="",
                in_metric=None,
                out_metric=None,
                label_override="10.0.0.50",
            )
        ],
    )
    layout = LayoutResult(
        tree=tree,
        canvas=Geometry(x=0, y=0, width=1920, height=1080),
        icon_size=48,
        scale=1.0,
    )
    caps = RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=True,
        supports_explicit_layout=True,
    )

    plan = RenderPolicy(RenderPolicyConfig(), capabilities=caps).build_plan(layout, "test")

    visual = plan.link_visuals[("host:1", "localnet:x")]
    assert visual.label_text == "10.0.0.50"


def test_default_vpn_link_rule_carries_metric_template() -> None:
    """The bundled vpn_localnet_dashed link rule has a non-empty metric_template
    so VPN links can show throughput when refs are present."""
    from zabbix_automap.config.render_policy import _default_link_rules

    rules = _default_link_rules()
    vpn_rule = next(r for r in rules if r.name == "vpn_localnet_dashed")

    assert vpn_rule.visual.metric_template == "↑${in}\n↓${out}"
