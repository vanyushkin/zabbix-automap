"""LinkRule matched by applied_rule selects dashed style for VPN links."""

from __future__ import annotations

from zabbix_automap.config.render_policy import (
    ElementRule,
    ElementVisualSpec,
    LinkRule,
    LinkVisualSpec,
    RenderPolicyConfig,
)
from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LabelPlacement,
    LayoutResult,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyLink,
    TopologyTree,
)
from zabbix_automap.render_policy.policy import RenderPolicy


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=False,
        supports_explicit_layout=True,
    )


def test_vpn_localnet_link_uses_dashed_style() -> None:
    cfg = RenderPolicyConfig(
        element_rules=[
            ElementRule(
                name="anything",
                match_node_type=NodeType.HOST,
                visual=ElementVisualSpec(),
            ),
            ElementRule(
                name="ln",
                match_node_metadata_kind="subnet_localnet",
                visual=ElementVisualSpec(),
            ),
        ],
        link_rules=[
            LinkRule(
                name="vpn_localnet_dashed",
                match_applied_rule="vpn_localnet_links",
                visual=LinkVisualSpec(style="dashed", label_template="VPN"),
            ),
            LinkRule(
                name="default",
                match_label_placement=LabelPlacement.LINK_LINE,
                visual=LinkVisualSpec(style="solid", label_template=""),
            ),
        ],
    )
    src = HierarchyNode(
        id="h",
        label="srv",
        node_type=NodeType.HOST,
        metadata=NodeMetadata(),
        geometry=Geometry(x=0, y=0, width=48, height=48),
    )
    tgt = HierarchyNode(
        id="ln",
        label="ln",
        node_type=NodeType.LOCALNET,
        metadata=NodeMetadata(kind="subnet_localnet"),
        geometry=Geometry(x=200, y=0, width=48, height=48),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[src, tgt],
        geometry=Geometry(x=0, y=0, width=400, height=200),
    )
    link = TopologyLink(
        source_id="h",
        target_id="ln",
        lca_node_id="root",
        in_metric=None,
        out_metric=None,
        label_placement=LabelPlacement.LINK_LINE,
        applied_rules=["vpn_localnet_links"],
    )
    layout = LayoutResult(
        tree=TopologyTree(root=root, links=[link]),
        canvas=Geometry(x=0, y=0, width=400, height=200),
        icon_size=48,
        scale=1.0,
    )
    plan = RenderPolicy(cfg, capabilities=_caps()).build_plan(layout, map_name="m")
    visual = plan.link_visuals[("h", "ln")]
    assert visual.style == "dashed"
    assert visual.label_text == "VPN"


def test_default_policy_dashes_vpn_localnet_links() -> None:
    """Default render policy should style vpn_localnet_links links as dashed."""
    from zabbix_automap.render_policy.defaults import default_render_policy

    cfg = default_render_policy()
    rule = next(r for r in cfg.link_rules if r.name == "vpn_localnet_dashed")
    assert rule.match_applied_rule == "vpn_localnet_links"
    assert rule.visual.style == "dashed"
    assert rule.visual.label_template == "VPN"


def test_link_without_vpn_applied_rule_does_not_match_dashed() -> None:
    """Regression: a regular link must not pick up the dashed visual."""
    cfg = RenderPolicyConfig(
        element_rules=[
            ElementRule(name="anything", match_node_type=NodeType.HOST, visual=ElementVisualSpec()),
            ElementRule(
                name="ln",
                match_node_metadata_kind="subnet_localnet",
                visual=ElementVisualSpec(),
            ),
        ],
        link_rules=[
            LinkRule(
                name="vpn",
                match_applied_rule="vpn_localnet_links",
                visual=LinkVisualSpec(style="dashed", label_template="VPN"),
            ),
            LinkRule(
                name="default",
                match_label_placement=LabelPlacement.LINK_LINE,
                visual=LinkVisualSpec(style="solid", label_template=""),
            ),
        ],
    )
    src = HierarchyNode(
        id="a",
        label="a",
        node_type=NodeType.HOST,
        metadata=NodeMetadata(),
        geometry=Geometry(x=0, y=0, width=48, height=48),
    )
    tgt = HierarchyNode(
        id="b",
        label="b",
        node_type=NodeType.LOCALNET,
        metadata=NodeMetadata(kind="subnet_localnet"),
        geometry=Geometry(x=200, y=0, width=48, height=48),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[src, tgt],
        geometry=Geometry(x=0, y=0, width=400, height=200),
    )
    link = TopologyLink(
        source_id="a",
        target_id="b",
        lca_node_id="root",
        in_metric=None,
        out_metric=None,
        label_placement=LabelPlacement.LINK_LINE,
        applied_rules=["unrelated_rule"],
    )
    layout = LayoutResult(
        tree=TopologyTree(root=root, links=[link]),
        canvas=Geometry(x=0, y=0, width=400, height=200),
        icon_size=48,
        scale=1.0,
    )
    plan = RenderPolicy(cfg, capabilities=_caps()).build_plan(layout, map_name="m")
    visual = plan.link_visuals[("a", "b")]
    assert visual.style == "solid"
