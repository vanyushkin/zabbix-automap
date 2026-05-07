"""Lowest Common Ancestor computation for TopologyLink.lca_node_id.

Phase 3 of the TopologyEngine pipeline (after rules have run, before layout)
fills in lca_node_id on every link by walking the tree to find the deepest
common ancestor of the link's source and target.

Algorithm: build the path from root to each endpoint (O(N)), zip them, take
the longest common prefix. Returns the root id if either endpoint is missing
(defensive — should not happen in practice).
"""

from __future__ import annotations

from zabbix_automap.contracts import HierarchyNode, NodeType, TopologyTree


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


def prune_empty_containers(tree: TopologyTree) -> int:
    """Remove all empty CONTAINER nodes from the tree (recursive).

    Pruning is bottom-up: a container's child-count is checked AFTER
    pruning its descendants, so containers that become empty due to
    pruning lower levels are also caught.

    The root container is NEVER pruned, even if empty.

    Returns: count of containers removed.
    """
    return _prune_recursive(tree.root, is_root=True)


def _prune_recursive(node: HierarchyNode, *, is_root: bool) -> int:
    """Prune empty container descendants. Returns count pruned.

    Modifies ``node.children`` in place. ``is_root`` is accepted for symmetry
    and future-proofing (root protection happens by entry point — root never
    appears in any other node's ``children`` list).
    """
    del is_root  # currently unused; protection enforced by entry point
    if not node.children:
        return 0

    # Recurse first (bottom-up) so containers that become empty after pruning
    # their own descendants are caught in the same pass.
    count = 0
    for child in node.children:
        count += _prune_recursive(child, is_root=False)

    # Keep non-containers (HOST/INTERNET/LOCALNET/etc.) and non-empty containers.
    new_children = [c for c in node.children if c.node_type != NodeType.CONTAINER or c.children]
    count += len(node.children) - len(new_children)
    node.children = new_children
    return count
