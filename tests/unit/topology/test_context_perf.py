"""Performance characteristics of TopologyContext mutations.

These tests do NOT measure wall-clock time; they assert that the context
maintains its inverse parent index correctly through every mutator
(``add_node``, ``move_node``, ``remove_node``, ``create_reference``,
``ensure_container``) — which is what gives ``parent_of`` its O(1)
characteristic.
"""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    TopologyTree,
)
from zabbix_automap.topology.context import TopologyContext


def _build_ctx() -> TopologyContext:
    tree = TopologyTree(
        root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
    )
    return TopologyContext(hosts=[], tree=tree)


class TestInverseParentIndex:
    def test_root_has_no_parent(self) -> None:
        ctx = _build_ctx()
        assert ctx.parent_of("root") is None

    def test_add_node_records_parent(self) -> None:
        ctx = _build_ctx()
        node = HierarchyNode(id="x", label="x", node_type=NodeType.HOST, metadata=NodeMetadata())
        ctx.add_node(node, "root")
        parent = ctx.parent_of("x")
        assert parent is not None and parent.id == "root"

    def test_ensure_container_records_parent(self) -> None:
        ctx = _build_ctx()
        with ctx.rule("test"):
            cnt = ctx.ensure_container("root", "City")
        parent = ctx.parent_of(cnt.id)
        assert parent is not None and parent.id == "root"

    def test_move_node_updates_parent(self) -> None:
        ctx = _build_ctx()
        with ctx.rule("test"):
            a = ctx.ensure_container("root", "A")
            b = ctx.ensure_container("root", "B")
        node = HierarchyNode(id="x", label="x", node_type=NodeType.HOST, metadata=NodeMetadata())
        ctx.add_node(node, a.id)
        ctx.move_node("x", b.id)
        parent = ctx.parent_of("x")
        assert parent is not None and parent.id == b.id

    def test_remove_node_drops_parent_entry(self) -> None:
        ctx = _build_ctx()
        node = HierarchyNode(id="x", label="x", node_type=NodeType.HOST, metadata=NodeMetadata())
        ctx.add_node(node, "root")
        ctx.remove_node("x")
        assert ctx.parent_of("x") is None

    def test_create_reference_records_parent(self) -> None:
        ctx = _build_ctx()
        src = HierarchyNode(id="src", label="src", node_type=NodeType.HOST, metadata=NodeMetadata())
        ctx.add_node(src, "root")
        with ctx.rule("test"):
            cnt = ctx.ensure_container("root", "Block")
            ref = ctx.create_reference("src", cnt.id)
        parent = ctx.parent_of(ref.id)
        assert parent is not None and parent.id == cnt.id

    def test_parent_of_uses_dict_lookup_not_scan(self) -> None:
        """The inverse index is the only source of truth for parent_of."""
        ctx = _build_ctx()
        node = HierarchyNode(id="x", label="x", node_type=NodeType.HOST, metadata=NodeMetadata())
        ctx.add_node(node, "root")
        # Corrupt the children list to prove parent_of does not scan them.
        ctx.tree.root.children.clear()
        parent = ctx.parent_of("x")
        assert parent is not None and parent.id == "root"
