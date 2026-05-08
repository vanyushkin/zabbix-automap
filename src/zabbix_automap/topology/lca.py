"""Lowest Common Ancestor computation for TopologyLink.lca_node_id.

After all rules have run, ``finalize_links`` walks the tree once to build a
path-to-node cache (id -> [root, ..., id]) and then resolves the LCA of every
link via prefix comparison on the two cached paths. On a 1000-host topology
with 2k links this trims ~2 M operations to ~50 K.
"""

from __future__ import annotations

from zabbix_automap.contracts import HierarchyNode, NodeType, TopologyTree


def compute_lca(tree: TopologyTree, node_id_a: str, node_id_b: str) -> str:
    """Return the id of the lowest common ancestor of two nodes in the tree.

    Convenience entry point for callers that need a one-off LCA outside the
    full ``finalize_links`` flow. Internally builds and discards a cache.
    """
    cache = _build_path_cache(tree.root)
    return _lca_from_cache(cache, node_id_a, node_id_b, tree.root.id)


def finalize_links(tree: TopologyTree) -> None:
    """Fill in lca_node_id on every link that doesn't already have one set."""
    cache = _build_path_cache(tree.root)
    root_id = tree.root.id
    for link in tree.links:
        if not link.lca_node_id:
            link.lca_node_id = _lca_from_cache(cache, link.source_id, link.target_id, root_id)


def _build_path_cache(root: HierarchyNode) -> dict[str, list[str]]:
    """DFS the tree once, returning ``id -> [root, ..., id]`` paths."""
    cache: dict[str, list[str]] = {}
    _build_path_cache_walk(root, [], cache)
    return cache


def _build_path_cache_walk(
    node: HierarchyNode, prefix: list[str], cache: dict[str, list[str]]
) -> None:
    new_prefix = [*prefix, node.id]
    cache[node.id] = new_prefix
    for child in node.children:
        _build_path_cache_walk(child, new_prefix, cache)


def _lca_from_cache(
    cache: dict[str, list[str]],
    node_id_a: str,
    node_id_b: str,
    root_id: str,
) -> str:
    """Resolve the LCA from two cached root-to-node paths."""
    path_a = cache.get(node_id_a)
    path_b = cache.get(node_id_b)
    if path_a is None or path_b is None:
        return root_id
    common = root_id
    for a, b in zip(path_a, path_b, strict=False):
        if a == b:
            common = a
        else:
            break
    return common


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
    """Prune empty container descendants. Returns count pruned."""
    del is_root
    if not node.children:
        return 0
    count = 0
    for child in node.children:
        count += _prune_recursive(child, is_root=False)
    new_children = [c for c in node.children if c.node_type != NodeType.CONTAINER or c.children]
    count += len(node.children) - len(new_children)
    node.children = new_children
    return count
