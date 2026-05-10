"""Link classification: short-local vs long/cross-container.

Used by :class:`HybridRoutingStrategy` to dispatch each link to the
right per-link router. Two buckets keep v1 simple; the spec defers
multi-bucket classifiers to a future iteration.
"""

from __future__ import annotations

from enum import StrEnum

from zabbix_automap.contracts import LayoutResult, NodeType, TopologyLink
from zabbix_automap.contracts.topology import HierarchyNode

_SHORT_DISTANCE_PX = 200


class LinkClass(StrEnum):
    """Two link buckets the hybrid router dispatches between."""

    SHORT_LOCAL = "short_local"
    LONG_CROSS_CONTAINER = "long_cross"


def classify_link(link: TopologyLink, layout: LayoutResult) -> LinkClass:
    """Classify ``link`` into one of two buckets.

    SHORT_LOCAL:
        Manhattan distance between icon centres <= 200 px AND both endpoints
        are direct children of the same parent container.
    LONG_CROSS_CONTAINER:
        Otherwise — including missing geometry (defensive fallback to A*).
    """
    src = _find_node(link.source_id, layout.tree.root)
    tgt = _find_node(link.target_id, layout.tree.root)
    if src is None or tgt is None or src.geometry is None or tgt.geometry is None:
        return LinkClass.LONG_CROSS_CONTAINER

    sx = src.geometry.x + src.geometry.width // 2
    sy = src.geometry.y + src.geometry.height // 2
    tx = tgt.geometry.x + tgt.geometry.width // 2
    ty = tgt.geometry.y + tgt.geometry.height // 2
    distance = abs(sx - tx) + abs(sy - ty)
    if distance > _SHORT_DISTANCE_PX:
        return LinkClass.LONG_CROSS_CONTAINER

    src_parent = _find_parent_id(link.source_id, layout.tree.root)
    tgt_parent = _find_parent_id(link.target_id, layout.tree.root)
    if src_parent != tgt_parent:
        return LinkClass.LONG_CROSS_CONTAINER

    return LinkClass.SHORT_LOCAL


def _find_node(node_id: str, root: HierarchyNode) -> HierarchyNode | None:
    """DFS for a node with the given id."""
    if root.id == node_id:
        return root
    for child in root.children:
        found = _find_node(node_id, child)
        if found is not None:
            return found
    return None


def _find_parent_id(node_id: str, root: HierarchyNode) -> str | None:
    """Return the id of the immediate parent container of ``node_id``, or None for root itself."""
    if root.node_type != NodeType.CONTAINER:
        return None
    for child in root.children:
        if child.id == node_id:
            return root.id
        nested = _find_parent_id(node_id, child)
        if nested is not None:
            return nested
    return None
