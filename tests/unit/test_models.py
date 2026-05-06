# tests/unit/test_models.py
from zabbix_automap.models import (
    HierarchyNode,
    HierarchyTree,
    RawHost,
    TopologyLink,
)


def test_raw_host_fields() -> None:
    h = RawHost(
        host_id="10001",
        hostname="web-01",
        display_name="Web Server 01",
        inventory={"location": "Russia"},
        groups=["Servers"],
        macros={"{$AUTOMAP_PEER}": "router-msk"},
        is_gateway=False,
        ip="10.0.0.1",
        link_in_item_id="",
        link_out_item_id="",
    )
    assert h.host_id == "10001"
    assert h.is_gateway is False


def test_hierarchy_node_defaults() -> None:
    node = HierarchyNode(id="root", label="Network", node_type="container")
    assert node.children == []
    assert node.x == 0
    assert node.width == 0


def test_hierarchy_tree_has_root_and_links() -> None:
    root = HierarchyNode(id="root", label="Network", node_type="container")
    tree = HierarchyTree(root=root)
    assert tree.links == []


def test_topology_link_fields() -> None:
    link = TopologyLink(
        source_id="host:10001",
        target_id="host:10002",
        in_item_id="55001",
        out_item_id="55002",
        lca_node_id="root/Russia",
    )
    assert link.lca_node_id == "root/Russia"
