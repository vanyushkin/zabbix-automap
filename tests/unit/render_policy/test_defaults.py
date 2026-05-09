"""Tests for default_render_policy() factory."""

from __future__ import annotations

from zabbix_automap.contracts import LabelPlacement, NodeType
from zabbix_automap.render_policy.defaults import default_render_policy


def test_default_factory_returns_config() -> None:
    cfg = default_render_policy()
    assert cfg.automap_marker == "[automap-managed]"
    assert cfg.default_label_template == "${label}"


def test_default_icons_cover_all_node_types() -> None:
    cfg = default_render_policy()
    for node_type in NodeType:
        assert node_type in cfg.icons.by_node_type, f"{node_type} missing"


def test_default_icons_role_mapping() -> None:
    cfg = default_render_policy()
    assert cfg.icons.by_role["router"] == "Router"
    assert cfg.icons.by_role["server"] == "Server"
    assert cfg.icons.by_role["hypervisor"] == "Server"
    assert cfg.icons.by_role["vm"] == "Server"
    assert cfg.icons.fallback == "Server"


def test_default_icons_role_mapping_includes_v1_7_role_icons() -> None:
    """Proxy / RDP / Bastion roles route to their custom Automap_* assets."""
    cfg = default_render_policy()
    assert cfg.icons.by_role["proxy"] == "Automap_Proxy"
    assert cfg.icons.by_role["rdp"] == "Automap_RDP"
    assert cfg.icons.by_role["bastion"] == "Automap_Bastion"


def test_default_element_rules_present() -> None:
    cfg = default_render_policy()
    rule_names = {r.name for r in cfg.element_rules}
    assert {
        "host_with_ip",
        "gateway_with_ip",
        "internet_cloud",
        "localnet_cloud",
        "dedicated_servers_container",
        "container",
    }.issubset(rule_names)


def test_default_container_rule_has_colors() -> None:
    cfg = default_render_policy()
    container_rule = next(r for r in cfg.element_rules if r.name == "container")
    assert container_rule.match_node_type == NodeType.CONTAINER
    assert container_rule.visual.background_color == "EAF4FF"
    assert container_rule.visual.border_color == "5A8AC6"


def test_default_link_rules_cover_label_placements() -> None:
    cfg = default_render_policy()
    placements = {r.match_label_placement for r in cfg.link_rules}
    assert LabelPlacement.LINK_LINE in placements
    assert LabelPlacement.NODE in placements
    assert LabelPlacement.NONE in placements


def test_default_link_line_rule_uses_metric_template() -> None:
    cfg = default_render_policy()
    rule = next(r for r in cfg.link_rules if r.match_label_placement == LabelPlacement.LINK_LINE)
    assert rule.visual.label_template == ""
    assert rule.visual.metric_template == "${in}\n${out}"


def test_default_internet_cloud_rule_matches_kind() -> None:
    cfg = default_render_policy()
    rule = next(r for r in cfg.element_rules if r.name == "internet_cloud")
    assert rule.match_node_metadata_kind == "internet_cloud"
    assert rule.visual.label_template == "Internet"
    assert rule.visual.icon_id == "Cloud"


def test_default_localnet_cloud_rule_matches_kind() -> None:
    cfg = default_render_policy()
    rule = next(r for r in cfg.element_rules if r.name == "localnet_cloud")
    assert rule.match_node_metadata_kind == "subnet_localnet"


def test_default_dedicated_servers_container_rule_present() -> None:
    cfg = default_render_policy()
    rule = next(r for r in cfg.element_rules if r.name == "dedicated_servers_container")
    assert rule.match_node_metadata_kind == "dedicated_servers"
    assert rule.visual.background_color == "F4F0FF"
    assert rule.visual.border_color == "9070C0"


def test_default_dedicated_servers_rule_precedes_container_rule() -> None:
    """dedicated_servers must match before the generic CONTAINER fallback."""
    cfg = default_render_policy()
    names = [r.name for r in cfg.element_rules]
    assert names.index("dedicated_servers_container") < names.index("container")
