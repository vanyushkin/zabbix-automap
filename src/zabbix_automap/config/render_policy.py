"""Pydantic config schema for RenderPolicy.

This is the user-facing surface of the rendering policy: declarative
match-then-style rules for elements (HierarchyNode) and links
(TopologyLink), plus icon defaults. The schema is consumed by
``RenderPolicy`` (see ``zabbix_automap.render_policy.policy``) which
translates a ``LayoutResult`` into a ``RenderPlan``.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from zabbix_automap.contracts import LabelPlacement, NodeType


class ElementVisualSpec(BaseModel):
    """Visual rule for a HierarchyNode that matches the rule's matcher."""

    icon_id: str | None = None
    label_template: str = "${label}"
    label_location: int = -1
    background_color: str | None = None
    border_color: str | None = None
    icon_off: str | None = None
    icon_disabled: str | None = None
    icon_maintenance: str | None = None
    metric_template: str = ""


class ElementRule(BaseModel):
    """Match-then-style rule for an element."""

    name: str
    match_node_type: NodeType | None = None
    match_role: str | None = None
    match_node_metadata_kind: str | None = None
    match_tag_key: str | None = None
    match_tag_value: str | None = None
    visual: ElementVisualSpec


class LinkVisualSpec(BaseModel):
    """Visual rule for a TopologyLink that matches the rule's matcher."""

    label_template: str = ""
    style: str = "solid"  # "solid" | "dashed"
    metric_template: str = ""  # ${in}/${out} placeholders; renderer substitutes


class LinkRule(BaseModel):
    """Match-then-style rule for a link."""

    name: str
    match_label_placement: LabelPlacement | None = None
    match_source_node_type: NodeType | None = None
    match_target_node_type: NodeType | None = None
    match_applied_rule: str | None = None
    visual: LinkVisualSpec


class IconConfig(BaseModel):
    """Icon resolution: by_role wins → by_node_type → fallback."""

    by_role: dict[str, str] = Field(default_factory=dict)
    by_node_type: dict[NodeType, str | None] = Field(default_factory=dict)
    fallback: str = "Server"


def _default_icons() -> IconConfig:
    return IconConfig(
        by_role={
            "router": "Router",
            "hypervisor": "Server",
            "vm": "Server",
            "server": "Server",
        },
        by_node_type={
            NodeType.INTERNET: "Cloud",
            NodeType.LOCALNET: "Cloud",
            NodeType.GATEWAY: "Router",
            NodeType.HOST: "Server",
            NodeType.CONTAINER: None,
            NodeType.REFERENCE: "Router",
            NodeType.WAYPOINT: "Automap_Waypoint",
        },
        fallback="Server",
    )


def _default_element_rules() -> list[ElementRule]:
    return [
        ElementRule(
            name="waypoint",
            match_node_type=NodeType.WAYPOINT,
            visual=ElementVisualSpec(
                icon_id="Automap_Waypoint",
                label_template="${label_text}",
                metric_template="↑${in}\n↓${out}",
            ),
        ),
        ElementRule(
            name="host_with_ip",
            match_node_type=NodeType.HOST,
            visual=ElementVisualSpec(
                label_template="${name}\n${ip}",
                metric_template="↑${in}\n↓${out}",
            ),
        ),
        ElementRule(
            name="gateway_with_ip",
            match_node_type=NodeType.GATEWAY,
            visual=ElementVisualSpec(label_template="${name}\n${ip}"),
        ),
        ElementRule(
            name="internet_cloud",
            match_node_metadata_kind="internet_cloud",
            visual=ElementVisualSpec(icon_id="Cloud", label_template="Internet"),
        ),
        ElementRule(
            name="localnet_cloud",
            match_node_metadata_kind="subnet_localnet",
            visual=ElementVisualSpec(icon_id="Cloud", label_template="${label}"),
        ),
        ElementRule(
            name="dedicated_servers_container",
            match_node_metadata_kind="dedicated_servers",
            visual=ElementVisualSpec(
                label_template="${label}",
                background_color="F4F0FF",
                border_color="9070C0",
            ),
        ),
        ElementRule(
            name="container",
            match_node_type=NodeType.CONTAINER,
            visual=ElementVisualSpec(
                label_template="${label}",
                background_color="EAF4FF",
                border_color="5A8AC6",
            ),
        ),
    ]


def _default_link_rules() -> list[LinkRule]:
    return [
        LinkRule(
            name="vpn_localnet_dashed",
            match_applied_rule="vpn_localnet_links",
            visual=LinkVisualSpec(
                label_template="VPN",
                style="dashed",
                metric_template="↑${in}\n↓${out}",
            ),
        ),
        LinkRule(
            name="link_line_speed",
            match_label_placement=LabelPlacement.LINK_LINE,
            visual=LinkVisualSpec(
                label_template="",
                style="solid",
                metric_template="${in}\n${out}",
            ),
        ),
        LinkRule(
            name="node_label_no_link_text",
            match_label_placement=LabelPlacement.NODE,
            visual=LinkVisualSpec(label_template="", style="solid"),
        ),
        LinkRule(
            name="quiet_link",
            match_label_placement=LabelPlacement.NONE,
            visual=LinkVisualSpec(label_template="", style="solid"),
        ),
    ]


class RenderPolicyConfig(BaseModel):
    """Top-level config consumed by RenderPolicy.

    Defaults populate the canonical icon/rule set so users who omit
    ``render_policy`` (or set it to ``{}``) get the built-in visual
    behavior. To override, supply only the fields you want to change —
    pydantic merges YAML on top of these defaults.
    """

    automap_marker: str = "[automap-managed]"
    icons: IconConfig = Field(default_factory=_default_icons)
    element_rules: list[ElementRule] = Field(default_factory=_default_element_rules)
    link_rules: list[LinkRule] = Field(default_factory=_default_link_rules)
    default_label_template: str = "${label}"
