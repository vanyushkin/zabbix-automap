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
        assert NodeType.WAYPOINT.value == "waypoint"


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


class TestNodeMetadataKindExtra:
    def test_kind_defaults_to_none(self) -> None:
        meta = NodeMetadata()
        assert meta.kind is None
        assert meta.extra == {}

    def test_kind_and_extra_round_trip(self) -> None:
        meta = NodeMetadata(kind="subnet_subblock", extra={"subnet": "10.0.0.0/24"})
        assert meta.kind == "subnet_subblock"
        assert meta.extra == {"subnet": "10.0.0.0/24"}

    def test_extra_is_string_only(self) -> None:
        # The annotation is dict[str, str]; this constructs a fresh map.
        meta = NodeMetadata(extra={"a": "b", "c": "d"})
        for k, v in meta.extra.items():
            assert isinstance(k, str)
            assert isinstance(v, str)

    def test_equality_includes_kind_and_extra(self) -> None:
        a = NodeMetadata(kind="x", extra={"k": "v"})
        b = NodeMetadata(kind="x", extra={"k": "v"})
        c = NodeMetadata(kind="y", extra={"k": "v"})
        assert a == b
        assert a != c


class TestGeometryHint:
    def test_geometry_hint_defaults_to_none(self) -> None:
        meta = NodeMetadata()
        assert meta.geometry_hint is None

    def test_geometry_hint_accepts_documented_values(self) -> None:
        """Verify that each of the four documented GeometryHint values can be set."""
        for value in ("bottom", "left-edge", "right-edge", "right"):
            meta = NodeMetadata(geometry_hint=value)
            assert meta.geometry_hint == value

    def test_geometry_hint_type_is_literal_with_four_values(self) -> None:
        """The contract type must be Literal[...] with exactly the four documented values."""
        from typing import get_args

        from zabbix_automap.contracts.topology import GeometryHint

        assert set(get_args(GeometryHint)) == {"bottom", "left-edge", "right-edge", "right"}


def test_node_metadata_host_metrics_default_empty() -> None:
    from zabbix_automap.contracts import NodeMetadata

    md = NodeMetadata()

    assert md.host_metrics == {}


def test_node_metadata_host_metrics_holds_item_refs() -> None:
    from zabbix_automap.contracts import ItemRef, NodeMetadata

    in_ref = ItemRef(item_id="1", technical_host="vm-x", key="net.if.in[eth0]")
    out_ref = ItemRef(item_id="2", technical_host="vm-x", key="net.if.out[eth0]")
    md = NodeMetadata(host_metrics={"in": in_ref, "out": out_ref})

    assert md.host_metrics["in"] is in_ref
    assert md.host_metrics["out"] is out_ref


def test_topology_link_label_override_default_empty() -> None:
    from zabbix_automap.contracts import TopologyLink

    link = TopologyLink(
        source_id="a", target_id="b", lca_node_id="", in_metric=None, out_metric=None
    )
    assert link.label_override == ""


def test_topology_link_label_override_can_be_set() -> None:
    from zabbix_automap.contracts import TopologyLink

    link = TopologyLink(
        source_id="a",
        target_id="b",
        lca_node_id="",
        in_metric=None,
        out_metric=None,
        label_override="10.0.0.50",
    )
    assert link.label_override == "10.0.0.50"
