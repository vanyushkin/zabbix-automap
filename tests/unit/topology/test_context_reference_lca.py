"""Pin test: REFERENCE-node LCA follows tree structure, not the source's position.

Invariant: lca(source_id, reference.id) == lca(source_id, parent_id_of_reference).
The reference is a normal tree node — LCA is NOT resolved back through
``metadata.source_node_id``.
"""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeType,
    TopologyTree,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.lca import compute_lca


def _build_tree() -> tuple[TopologyTree, TopologyContext]:
    """Build a small tree and return both the tree and a wired context.

    Structure::

        root
        ├── city_a
        │   └── host
        └── city_b
    """
    host = HierarchyNode(id="host", label="host", node_type=NodeType.HOST)
    city_a = HierarchyNode(
        id="city_a", label="City A", node_type=NodeType.CONTAINER, children=[host]
    )
    city_b = HierarchyNode(id="city_b", label="City B", node_type=NodeType.CONTAINER)
    root = HierarchyNode(
        id="root",
        label="Network",
        node_type=NodeType.CONTAINER,
        children=[city_a, city_b],
    )
    tree = TopologyTree(root=root)
    ctx = TopologyContext(hosts=[], tree=tree)
    return tree, ctx


def test_reference_metadata_source_node_id() -> None:
    """The returned REFERENCE node points back to the source via source_node_id."""
    _tree, ctx = _build_tree()
    ref = ctx.create_reference(source_id="host", parent_id="city_b")

    assert ref.node_type == NodeType.REFERENCE
    assert ref.metadata.source_node_id == "host"
    assert ref.id != "host"


def test_reference_lca_with_source_is_root() -> None:
    """LCA between a REFERENCE node and its source follows tree structure.

    ``host`` lives under ``city_a``; its REFERENCE lives under ``city_b``.
    Both branches diverge at ``root``, so ``lca(host, reference) == "root"``.
    No aliasing: the LCA algorithm sees the reference as a normal node placed
    in ``city_b``, not as a proxy for ``host``'s original position.
    """
    tree, ctx = _build_tree()
    ref = ctx.create_reference(source_id="host", parent_id="city_b")

    result = compute_lca(tree, "host", ref.id)

    assert result == "root", (
        f"Expected lca(host, {ref.id!r}) == 'root', got {result!r}. "
        "LCA aliasing through source_node_id would have returned 'city_a'."
    )
