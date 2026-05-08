from __future__ import annotations

from unittest.mock import patch

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeType,
    TopologyLink,
    TopologyTree,
)
from zabbix_automap.topology import lca as lca_mod
from zabbix_automap.topology.lca import (
    compute_lca,
    finalize_links,
    prune_empty_containers,
)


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
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[a, b])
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


class TestPruneEmptyContainers:
    def test_prunes_simple_empty_container(self) -> None:
        empty = HierarchyNode(id="root/empty", label="empty", node_type=NodeType.CONTAINER)
        root = HierarchyNode(
            id="root", label="root", node_type=NodeType.CONTAINER, children=[empty]
        )
        tree = TopologyTree(root=root)

        count = prune_empty_containers(tree)

        assert count == 1
        assert root.children == []

    def test_does_not_prune_non_empty(self) -> None:
        host = HierarchyNode(id="root/A/h", label="h", node_type=NodeType.HOST)
        a = HierarchyNode(id="root/A", label="A", node_type=NodeType.CONTAINER, children=[host])
        root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[a])
        tree = TopologyTree(root=root)

        count = prune_empty_containers(tree)

        assert count == 0
        assert len(root.children) == 1

    def test_does_not_prune_non_container_leaves(self) -> None:
        """A HOST node with no children is NOT a container; it's a valid leaf."""
        host = HierarchyNode(id="root/h", label="h", node_type=NodeType.HOST)
        root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[host])
        tree = TopologyTree(root=root)

        prune_empty_containers(tree)

        assert host in root.children

    def test_recursive_prune_chains(self) -> None:
        """A → B → C, all empty containers. After prune, root has no children."""
        c = HierarchyNode(id="root/A/B/C", label="C", node_type=NodeType.CONTAINER)
        b = HierarchyNode(id="root/A/B", label="B", node_type=NodeType.CONTAINER, children=[c])
        a = HierarchyNode(id="root/A", label="A", node_type=NodeType.CONTAINER, children=[b])
        root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[a])
        tree = TopologyTree(root=root)

        count = prune_empty_containers(tree)

        assert count == 3
        assert root.children == []

    def test_does_not_prune_root_even_if_empty(self) -> None:
        root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER)
        tree = TopologyTree(root=root)
        prune_empty_containers(tree)
        # Root still exists
        assert tree.root.id == "root"

    def test_keeps_internet_and_localnet_nodes(self) -> None:
        """LOCALNET and INTERNET nodes have no children but are NOT containers — keep them."""
        cloud = HierarchyNode(id="root/cloud", label="Internet", node_type=NodeType.INTERNET)
        root = HierarchyNode(
            id="root", label="root", node_type=NodeType.CONTAINER, children=[cloud]
        )
        tree = TopologyTree(root=root)

        prune_empty_containers(tree)

        assert cloud in root.children


class TestLCACache:
    def test_finalize_links_builds_path_cache_once(self) -> None:
        """The path-to-node cache must be built once per finalize_links call,
        not once per link."""
        a = HierarchyNode(id="a", label="a", node_type=NodeType.HOST)
        b = HierarchyNode(id="b", label="b", node_type=NodeType.HOST)
        c = HierarchyNode(id="c", label="c", node_type=NodeType.HOST)
        root = HierarchyNode(id="root", label="r", node_type=NodeType.CONTAINER, children=[a, b, c])
        tree = TopologyTree(
            root=root,
            links=[
                TopologyLink(
                    source_id="a",
                    target_id="b",
                    lca_node_id="",
                    in_metric=None,
                    out_metric=None,
                ),
                TopologyLink(
                    source_id="b",
                    target_id="c",
                    lca_node_id="",
                    in_metric=None,
                    out_metric=None,
                ),
                TopologyLink(
                    source_id="a",
                    target_id="c",
                    lca_node_id="",
                    in_metric=None,
                    out_metric=None,
                ),
            ],
        )

        with patch.object(lca_mod, "_build_path_cache", wraps=lca_mod._build_path_cache) as wrapped:
            lca_mod.finalize_links(tree)

        assert wrapped.call_count == 1
        for link in tree.links:
            assert link.lca_node_id == "root"

    def test_lca_correctness_with_three_levels(self) -> None:
        leaf1 = HierarchyNode(id="l1", label="l1", node_type=NodeType.HOST)
        leaf2 = HierarchyNode(id="l2", label="l2", node_type=NodeType.HOST)
        sub_a = HierarchyNode(id="sub_a", label="A", node_type=NodeType.CONTAINER, children=[leaf1])
        sub_b = HierarchyNode(id="sub_b", label="B", node_type=NodeType.CONTAINER, children=[leaf2])
        root = HierarchyNode(
            id="root",
            label="r",
            node_type=NodeType.CONTAINER,
            children=[sub_a, sub_b],
        )
        tree = TopologyTree(
            root=root,
            links=[
                TopologyLink(
                    source_id="l1",
                    target_id="l2",
                    lca_node_id="",
                    in_metric=None,
                    out_metric=None,
                )
            ],
        )
        lca_mod.finalize_links(tree)
        assert tree.links[0].lca_node_id == "root"
