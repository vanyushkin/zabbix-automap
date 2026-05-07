from __future__ import annotations

from zabbix_automap.contracts.topology import (
    HierarchyNode,
    ItemRef,
    LabelPlacement,
    NodeMetadata,
    NodeType,
    TopologyLink,
    TopologyTree,
)


class TestNodeType:
    def test_values(self) -> None:
        assert NodeType.CONTAINER.value == "container"
        assert NodeType.HOST.value == "host"
        assert NodeType.GATEWAY.value == "gateway"
        assert NodeType.INTERNET.value == "internet"
        assert NodeType.LOCALNET.value == "localnet"
        assert NodeType.REFERENCE.value == "reference"


class TestLabelPlacement:
    def test_values(self) -> None:
        assert LabelPlacement.NODE.value == "node"
        assert LabelPlacement.LINK_LINE.value == "link_line"
        assert LabelPlacement.NONE.value == "none"


class TestNodeMetadata:
    def test_default_construction(self) -> None:
        m = NodeMetadata()
        assert m.host is None
        assert m.source_node_id is None
        assert m.applied_rules == []

    def test_records_rules(self) -> None:
        m = NodeMetadata(applied_rules=["initial_placement", "router.inner_placement"])
        assert "router.inner_placement" in m.applied_rules


class TestHierarchyNode:
    def test_construction_minimal(self) -> None:
        n = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER)
        assert n.children == []
        assert n.geometry is None

    def test_can_have_children(self) -> None:
        child = HierarchyNode(id="root/A", label="A", node_type=NodeType.HOST)
        root = HierarchyNode(
            id="root", label="root", node_type=NodeType.CONTAINER, children=[child]
        )
        assert len(root.children) == 1
        assert root.children[0].id == "root/A"

    # Note: geometry assignment test lives in test_layout.py (Task 1.4)
    # because Geometry is defined there.


class TestItemRef:
    def test_construction(self) -> None:
        ref = ItemRef(item_id="42", technical_host="host-1", key="net.if.in[eth0]")
        assert ref.item_id == "42"
        assert ref.technical_host == "host-1"
        assert ref.key == "net.if.in[eth0]"


class TestTopologyLink:
    def test_default_label_placement_is_none(self) -> None:
        link = TopologyLink(
            source_id="A", target_id="B", lca_node_id="root", in_metric=None, out_metric=None
        )
        assert link.label_placement == LabelPlacement.NONE
        assert link.applied_rules == []

    def test_with_metrics(self) -> None:
        ref = ItemRef(item_id="1", technical_host="h", key="k")
        link = TopologyLink(
            source_id="A",
            target_id="B",
            lca_node_id="root",
            in_metric=ref,
            out_metric=ref,
            label_placement=LabelPlacement.LINK_LINE,
        )
        assert link.in_metric is not None
        assert link.label_placement == LabelPlacement.LINK_LINE


class TestTopologyTree:
    def test_construction(self) -> None:
        root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER)
        tree = TopologyTree(root=root, links=[])
        assert tree.root.id == "root"
        assert tree.links == []

    def test_default_links_empty(self) -> None:
        root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER)
        tree = TopologyTree(root=root)
        assert tree.links == []
