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
_HUB_DEGREE_THRESHOLD = 4


class LinkClass(StrEnum):
    """Two link buckets the hybrid router dispatches between."""

    SHORT_LOCAL = "short_local"
    LONG_CROSS_CONTAINER = "long_cross"


def classify_link(
    link: TopologyLink,
    layout: LayoutResult,
    *,
    hub_threshold: int = _HUB_DEGREE_THRESHOLD,
) -> LinkClass:
    """Classify ``link`` into one of two buckets.

    SHORT_LOCAL:
        Manhattan distance between icon centres <= 200 px AND both endpoints
        are direct children of the same parent container AND neither endpoint
        has degree >= ``hub_threshold`` inside that container.
    LONG_CROSS_CONTAINER:
        Otherwise — including missing geometry (defensive fallback to A*),
        cross-container links, long-distance links, and links where either
        endpoint is a high-degree hub (>= ``hub_threshold`` neighbours in
        the same nearest-ancestor container).  High-degree endpoints are
        dispatched to A* to avoid the gap_fill starburst pattern that
        produces internal crossings in dense subnets.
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

    if _has_high_degree_endpoint(link, layout, threshold=hub_threshold):
        return LinkClass.LONG_CROSS_CONTAINER

    return LinkClass.SHORT_LOCAL


def _has_high_degree_endpoint(
    link: TopologyLink,
    layout: LayoutResult,
    *,
    threshold: int,
) -> bool:
    """Return True if either endpoint has >= ``threshold`` neighbours in its
    nearest-ancestor container.

    Degree is counted as the number of links in ``layout.tree.links`` where
    one end is the endpoint and the other end shares the same nearest-ancestor
    container.  Only intra-container neighbours count; cross-container links
    do not contribute to the degree.
    """
    parent_cache: dict[str, str | None] = {}

    def _cached_parent(node_id: str) -> str | None:
        if node_id not in parent_cache:
            parent_cache[node_id] = _find_parent_id(node_id, layout.tree.root)
        return parent_cache[node_id]

    for endpoint_id in (link.source_id, link.target_id):
        my_container = _cached_parent(endpoint_id)
        if my_container is None:
            continue
        degree = 0
        for other in layout.tree.links:
            if other.source_id == endpoint_id:
                neighbour_id = other.target_id
            elif other.target_id == endpoint_id:
                neighbour_id = other.source_id
            else:
                continue
            if _cached_parent(neighbour_id) == my_container:
                degree += 1
        if degree >= threshold:
            return True
    return False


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
