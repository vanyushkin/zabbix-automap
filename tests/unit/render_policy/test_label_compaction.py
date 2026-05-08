"""Tests for per-scope label compaction in render policy defaults."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from zabbix_automap.config.render_policy import ElementRule, RenderPolicyConfig
from zabbix_automap.contracts import NodeType


def _line_count_for(rule: ElementRule) -> int:
    """Count text lines in label_template + metric_template combined."""
    parts: list[str] = []
    if rule.visual.label_template:
        parts.append(rule.visual.label_template)
    if rule.visual.metric_template:
        parts.append(rule.visual.metric_template)
    combined = "\n".join(parts)
    return combined.count("\n") + 1 if combined else 0


@pytest.mark.parametrize(
    ("compaction", "host_lines", "waypoint_lines"),
    [
        ("full", 4, 2),
        ("compact", 2, 2),
        ("minimal", 1, 1),
    ],
)
def test_label_compaction_modes(compaction: str, host_lines: int, waypoint_lines: int) -> None:
    cfg = RenderPolicyConfig(
        label_compaction=compaction  # type: ignore[arg-type]
    )
    host_rule = next(r for r in cfg.element_rules if r.match_node_type == NodeType.HOST)
    wp_rule = next(r for r in cfg.element_rules if r.match_node_type == NodeType.WAYPOINT)
    assert _line_count_for(host_rule) == host_lines
    assert _line_count_for(wp_rule) == waypoint_lines


def test_label_compaction_default_is_full() -> None:
    cfg = RenderPolicyConfig()
    assert cfg.label_compaction == "full"


def test_compact_drops_ip_keeps_metrics() -> None:
    cfg = RenderPolicyConfig(label_compaction="compact")
    host_rule = next(r for r in cfg.element_rules if r.match_node_type == NodeType.HOST)
    combined = host_rule.visual.label_template + "\n" + host_rule.visual.metric_template
    assert "${ip}" not in combined
    assert "${in}" in combined or "↑" in combined


def test_minimal_keeps_only_name_for_host() -> None:
    cfg = RenderPolicyConfig(label_compaction="minimal")
    host_rule = next(r for r in cfg.element_rules if r.match_node_type == NodeType.HOST)
    assert host_rule.visual.label_template.strip() == "${name}"
    assert host_rule.visual.metric_template == ""


def test_label_compaction_invalid_rejected() -> None:
    bad_value: Any = "weird"
    with pytest.raises(ValidationError):
        RenderPolicyConfig(label_compaction=bad_value)
