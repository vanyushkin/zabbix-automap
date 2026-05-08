"""Default RenderPolicyConfig — preserves current rendering behavior.

Provides ``default_render_policy()`` factory returning a config that
matches the hardcoded behavior of the legacy renderer (icons by role,
default label format, default container colors, automap_marker preset).
"""

from __future__ import annotations

from zabbix_automap.config.render_policy import (
    ElementRule,
    ElementVisualSpec,
    IconConfig,
    LinkRule,
    LinkVisualSpec,
    RenderPolicyConfig,
)
from zabbix_automap.contracts import LabelPlacement, NodeType


def default_render_policy() -> RenderPolicyConfig:
    """Build a RenderPolicyConfig that matches current rendering behavior."""
    return RenderPolicyConfig(
        automap_marker="[automap-managed]",
        icons=IconConfig(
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
            },
            fallback="Server",
        ),
        default_label_template="${label}",
        element_rules=[
            ElementRule(
                name="host_with_ip",
                match_node_type=NodeType.HOST,
                visual=ElementVisualSpec(label_template="${name}\n${ip}"),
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
        ],
        link_rules=[
            LinkRule(
                name="vpn_localnet_dashed",
                match_applied_rule="vpn_localnet_links",
                visual=LinkVisualSpec(label_template="VPN", style="dashed"),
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
        ],
    )
