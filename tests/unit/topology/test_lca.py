from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeType,
    TopologyLink,
    TopologyTree,
)
from zabbix_automap.topology.lca import compute_lca, finalize_links


def _build_tree() -> TopologyTree:
    """Build a tree:
        root
        ├── A
        │   ├── A1
        │   └── A2
        └── B
            └── B1
    """
    a1 = HierarchyNode(id="A1", label="A1", node_type=NodeType.HOST)
    a2 = HierarchyNode(id="A2", label="A2", node_type=NodeType.HOST)
    a = HierarchyNode(id="A", label="A", node_type=NodeType.CONTAINER, children=[a1, a2])
    b1 = HierarchyNode(id="B1", label="B1", node_type=NodeType.HOST)
    b = HierarchyNode(id="B", label="B", node_type=NodeType.CONTAINER, children=[b1])
    root = HierarchyNode(
        id="root", label="root", node_type=NodeType.CONTAINER, children=[a, b]
    )
    return TopologyTree(root=root)


class TestComputeLca:
    def test_siblings_have_parent_as_lca(self) -> None:
        tree = _build_tree()
        assert compute_lca(tree, "A1", "A2") == "A"

    def test_cousins_have_root_as_lca(self) -> None:
        tree = _build_tree()
        assert compute_lca(tree, "A1", "B1") == "root"

    def test_self_is_own_lca(self) -> None:
        tree = _build_tree()
        assert compute_lca(tree, "A1", "A1") == "A1"

    def test_ancestor_is_lca_of_descendant(self) -> None:
        tree = _build_tree()
        assert compute_lca(tree, "A", "A1") == "A"
        assert compute_lca(tree, "A1", "A") == "A"

    def test_root_is_lca_when_either_node_missing(self) -> None:
        tree = _build_tree()
        assert compute_lca(tree, "A1", "missing") == "root"
        assert compute_lca(tree, "missing", "A1") == "root"

    def test_root_is_lca_when_both_missing(self) -> None:
        tree = _build_tree()
        assert compute_lca(tree, "missing-a", "missing-b") == "root"


class TestFinalizeLinks:
    def test_fills_in_missing_lca(self) -> None:
        tree = _build_tree()
        tree.links.append(
            TopologyLink(
                source_id="A1",
                target_id="A2",
                lca_node_id="",
                in_metric=None,
                out_metric=None,
            )
        )
        finalize_links(tree)
        assert tree.links[0].lca_node_id == "A"

    def test_does_not_overwrite_existing_lca(self) -> None:
        tree = _build_tree()
        tree.links.append(
            TopologyLink(
                source_id="A1",
                target_id="B1",
                lca_node_id="A",
                in_metric=None,
                out_metric=None,
            )
        )
        finalize_links(tree)
        # explicit lca_node_id="A" preserved (rules have authority over engine)
        assert tree.links[0].lca_node_id == "A"

    def test_handles_empty_links_list(self) -> None:
        tree = _build_tree()
        finalize_links(tree)
        assert tree.links == []

    def test_fills_multiple_links(self) -> None:
        tree = _build_tree()
        tree.links.extend(
            [
                TopologyLink(
                    source_id="A1",
                    target_id="A2",
                    lca_node_id="",
                    in_metric=None,
                    out_metric=None,
                ),
                TopologyLink(
                    source_id="A1",
                    target_id="B1",
                    lca_node_id="",
                    in_metric=None,
                    out_metric=None,
                ),
            ]
        )
        finalize_links(tree)
        assert tree.links[0].lca_node_id == "A"
        assert tree.links[1].lca_node_id == "root"
