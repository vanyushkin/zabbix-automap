"""Lowest Common Ancestor computation for TopologyLink.lca_node_id.

Phase 3 of the TopologyEngine pipeline (after rules have run, before layout)
fills in lca_node_id on every link by walking the tree to find the deepest
common ancestor of the link's source and target.

Algorithm: build the path from root to each endpoint (O(N)), zip them, take
the longest common prefix. Returns the root id if either endpoint is missing
(defensive — should not happen in practice).
"""

from __future__ import annotations

from zabbix_automap.contracts import HierarchyNode, TopologyTree


def compute_lca(tree: TopologyTree, node_id_a: str, node_id_b: str) -> str:
    """Return the id of the lowest common ancestor of two nodes in the tree.

    If either node id is not found in the tree, returns the root id (defensive
    fallback — caller can decide whether to log/raise on this case).
    If one node is the ancestor of the other, returns that node's id.
    If both ids are the same, returns that id.
    """
    path_a = _path_to_node(tree.root, node_id_a)
    path_b = _path_to_node(tree.root, node_id_b)
    if path_a is None or path_b is None:
        return tree.root.id
    common = ""
    for a, b in zip(path_a, path_b, strict=False):
        if a == b:
            common = a
        else:
            break
    return common or tree.root.id


def _path_to_node(root: HierarchyNode, target_id: str) -> list[str] | None:
    """DFS for target_id; returns list of node ids from root to target (inclusive),
    or None if not found."""
    if root.id == target_id:
        return [root.id]
    for child in root.children:
        sub = _path_to_node(child, target_id)
        if sub is not None:
            return [root.id, *sub]
    return None


def finalize_links(tree: TopologyTree) -> None:
    """Fill in lca_node_id on every link that doesn't already have one set."""
    for link in tree.links:
        if not link.lca_node_id:
            link.lca_node_id = compute_lca(tree, link.source_id, link.target_id)
