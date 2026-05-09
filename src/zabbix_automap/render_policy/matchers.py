"""ElementMatcher / LinkMatcher for RenderPolicy rules.

Each matcher tests whether a HierarchyNode (or TopologyLink) satisfies
the configured criteria — used by RenderPolicy to pick the right
visual rule for each element.
"""

from __future__ import annotations

from dataclasses import dataclass

from zabbix_automap.contracts import (
    HierarchyNode,
    LabelPlacement,
    NodeType,
    TopologyLink,
)


@dataclass(frozen=True)
class ElementMatcher:
    """Matches a HierarchyNode by node_type, role, kind, and/or tag."""

    node_type: NodeType | None = None
    role: str | None = None
    kind: str | None = None
    tag_key: str | None = None
    tag_value: str | None = None

    def matches(self, node: HierarchyNode) -> bool:
        """Return True iff ``node`` satisfies every configured matcher field (logical AND)."""
        if self.node_type is not None and node.node_type != self.node_type:
            return False
        if self.kind is not None and node.metadata.kind != self.kind:
            return False
        if self.role is not None and not self._role_match(node, self.role):
            return False
        return self.tag_key is None or self._tag_match(node, self.tag_key, self.tag_value)

    @staticmethod
    def _role_match(node: HierarchyNode, role: str) -> bool:
        host = node.metadata.host
        return host is not None and host.role is not None and host.role.value == role

    @staticmethod
    def _tag_match(node: HierarchyNode, key: str, value: str | None) -> bool:
        host = node.metadata.host
        if host is None:
            return False
        values = host.raw.tags.get(key, [])
        if value is not None:
            return value in values
        return bool(values)


@dataclass(frozen=True)
class LinkMatcher:
    """Matches a TopologyLink by label_placement, node types, and applied rule."""

    label_placement: LabelPlacement | None = None
    source_node_type: NodeType | None = None
    target_node_type: NodeType | None = None
    applied_rule: str | None = None

    def matches(self, link: TopologyLink, source: HierarchyNode, target: HierarchyNode) -> bool:
        """Return True iff ``link`` and its endpoints satisfy every configured matcher field."""
        if self.label_placement is not None and link.label_placement != self.label_placement:
            return False
        if self.source_node_type is not None and source.node_type != self.source_node_type:
            return False
        if self.target_node_type is not None and target.node_type != self.target_node_type:
            return False
        return not (self.applied_rule is not None and self.applied_rule not in link.applied_rules)
