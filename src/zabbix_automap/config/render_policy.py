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
    background_color: str | None = None
    border_color: str | None = None
    icon_off: str | None = None
    icon_disabled: str | None = None
    icon_maintenance: str | None = None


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


class RenderPolicyConfig(BaseModel):
    """Top-level config consumed by RenderPolicy.

    Defaults preserve current rendering behavior; users can override via YAML.
    """

    automap_marker: str = "[automap-managed]"
    icons: IconConfig = Field(default_factory=IconConfig)
    element_rules: list[ElementRule] = Field(default_factory=list)
    link_rules: list[LinkRule] = Field(default_factory=list)
    default_label_template: str = "${label}"
