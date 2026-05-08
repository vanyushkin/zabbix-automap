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
        if self.node_type is not None and node.node_type != self.node_type:
            return False
        if self.role is not None:
            host = node.metadata.host
            if host is None or host.role is None or host.role.value != self.role:
                return False
        if self.kind is not None and node.metadata.kind != self.kind:
            return False
        if self.tag_key is not None:
            host = node.metadata.host
            if host is None:
                return False
            values = host.raw.tags.get(self.tag_key, [])
            if self.tag_value is not None:
                if self.tag_value not in values:
                    return False
            else:
                if not values:
                    return False
        return True


@dataclass(frozen=True)
class LinkMatcher:
    """Matches a TopologyLink by label_placement, source_node_type, target_node_type."""

    label_placement: LabelPlacement | None = None
    source_node_type: NodeType | None = None
    target_node_type: NodeType | None = None

    def matches(self, link: TopologyLink, source: HierarchyNode, target: HierarchyNode) -> bool:
        if self.label_placement is not None and link.label_placement != self.label_placement:
            return False
        if self.source_node_type is not None and source.node_type != self.source_node_type:
            return False
        return not (self.target_node_type is not None and target.node_type != self.target_node_type)
