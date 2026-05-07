"""Tests for the RenderPolicyConfig pydantic schema."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from zabbix_automap.config.render_policy import (
    ElementRule,
    ElementVisualSpec,
    IconConfig,
    LinkRule,
    LinkVisualSpec,
    RenderPolicyConfig,
)
from zabbix_automap.contracts import LabelPlacement, NodeType


def test_render_policy_config_defaults() -> None:
    cfg = RenderPolicyConfig()
    assert cfg.automap_marker == "[automap-managed]"
    assert cfg.icons.fallback == "Server"
    assert cfg.icons.by_role == {}
    assert cfg.icons.by_node_type == {}
    assert cfg.element_rules == []
    assert cfg.link_rules == []
    assert cfg.default_label_template == "${label}"


def test_element_visual_spec_defaults() -> None:
    spec = ElementVisualSpec()
    assert spec.icon_id is None
    assert spec.label_template == "${label}"
    assert spec.background_color is None
    assert spec.border_color is None


def test_link_visual_spec_defaults() -> None:
    spec = LinkVisualSpec()
    assert spec.label_template == ""
    assert spec.style == "solid"


def test_element_rule_rejects_invalid_node_type() -> None:
    with pytest.raises(ValidationError):
        ElementRule.model_validate(
            {
                "name": "bad",
                "match_node_type": "not-a-node-type",
                "visual": {},
            }
        )


def test_link_rule_rejects_invalid_label_placement() -> None:
    with pytest.raises(ValidationError):
        LinkRule.model_validate(
            {
                "name": "bad",
                "match_label_placement": "not-a-placement",
                "visual": {},
            }
        )


def test_full_yaml_like_roundtrip() -> None:
    payload = {
        "automap_marker": "[managed]",
        "icons": {
            "by_role": {"router": "Router", "server": "Server"},
            "by_node_type": {"internet": "Cloud", "container": None},
            "fallback": "Workstation",
        },
        "element_rules": [
            {
                "name": "host_label",
                "match_node_type": "host",
                "match_role": "server",
                "visual": {
                    "label_template": "${name}\n${ip}",
                    "background_color": "EAF4FF",
                    "border_color": "5A8AC6",
                },
            }
        ],
        "link_rules": [
            {
                "name": "speed_link",
                "match_label_placement": "link_line",
                "match_source_node_type": "gateway",
                "match_target_node_type": "internet",
                "visual": {"label_template": "${speed}", "style": "dashed"},
            }
        ],
        "default_label_template": "${label}",
    }
    cfg = RenderPolicyConfig.model_validate(payload)
    assert cfg.automap_marker == "[managed]"
    assert cfg.icons.by_role["router"] == "Router"
    assert cfg.icons.by_node_type[NodeType.INTERNET] == "Cloud"
    assert cfg.icons.by_node_type[NodeType.CONTAINER] is None
    assert cfg.icons.fallback == "Workstation"

    assert len(cfg.element_rules) == 1
    rule = cfg.element_rules[0]
    assert rule.name == "host_label"
    assert rule.match_node_type == NodeType.HOST
    assert rule.match_role == "server"
    assert rule.visual.label_template == "${name}\n${ip}"
    assert rule.visual.background_color == "EAF4FF"
    assert rule.visual.border_color == "5A8AC6"

    assert len(cfg.link_rules) == 1
    lrule = cfg.link_rules[0]
    assert lrule.match_label_placement == LabelPlacement.LINK_LINE
    assert lrule.match_source_node_type == NodeType.GATEWAY
    assert lrule.match_target_node_type == NodeType.INTERNET
    assert lrule.visual.style == "dashed"


def test_icon_config_supports_none_for_node_types() -> None:
    cfg = IconConfig.model_validate({"by_node_type": {"container": None}})
    assert cfg.by_node_type[NodeType.CONTAINER] is None


def test_element_rule_minimal_payload() -> None:
    rule = ElementRule.model_validate({"name": "minimal", "visual": {}})
    assert rule.name == "minimal"
    assert rule.match_node_type is None
    assert rule.match_role is None
    assert rule.match_tag_key is None
    assert rule.match_tag_value is None
    assert rule.visual.label_template == "${label}"
