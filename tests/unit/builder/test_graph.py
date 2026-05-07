# tests/unit/builder/test_graph.py
from typing import Any

from tests.conftest import make_host
from zabbix_automap.builder.graph import build_tree
from zabbix_automap.config.schema import (
    ConnectivityConfig,
    GroupingConfig,
    GroupingLevel,
)
from zabbix_automap.models import HierarchyNode


def _grouping(*fields: str) -> GroupingConfig:
    return GroupingConfig(
        strategy="inventory",
        levels=[GroupingLevel(inventory_field=f) for f in fields],
        fallback_label="Unknown",
    )


def _grouping_with_fallback(*fields_and_flags: tuple[str, bool]) -> GroupingConfig:
    levels = [
        GroupingLevel(inventory_field=f, fallback_to_parent=flag) for f, flag in fields_and_flags
    ]
    return GroupingConfig(strategy="inventory", levels=levels, fallback_label="Unknown")


def _conn(**kwargs: Any) -> ConnectivityConfig:
    return ConnectivityConfig(**kwargs)


# ─── Existing placement tests (keep) ─────────────────────────────────────────


def test_single_host_placed_under_container() -> None:
    hosts = [make_host("1", "web-01", inventory={"location": "Russia"})]
    tree = build_tree(hosts, _grouping("location"), _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    assert any(n.label == "web-01" for n in russia.children)


def test_hosts_grouped_by_inventory() -> None:
    hosts = [
        make_host("1", "web-01", inventory={"location": "Russia"}),
        make_host("2", "web-02", inventory={"location": "Germany"}),
    ]
    tree = build_tree(hosts, _grouping("location"), _conn())
    labels = {n.label for n in tree.root.children}
    assert "Russia" in labels
    assert "Germany" in labels


def test_gateway_node_type() -> None:
    hosts = [make_host("1", "router-msk", groups=["Routers"], is_gateway=True)]
    tree = build_tree(hosts, _grouping("location"), _conn())
    all_nodes: list[HierarchyNode] = []

    def collect(node: HierarchyNode) -> None:
        all_nodes.append(node)
        for c in node.children:
            collect(c)

    collect(tree.root)
    gw = next((n for n in all_nodes if n.label == "router-msk"), None)
    assert gw is not None
    assert gw.node_type == "gateway"


def test_fallback_to_parent_places_host_in_parent_container() -> None:
    host = make_host(
        "1",
        "router-01",
        inventory={"location": "Russia", "site_city": "Moscow", "tag": ""},
    )
    grouping = _grouping_with_fallback(
        ("location", False),
        ("site_city", False),
        ("tag", True),
    )
    tree = build_tree([host], grouping, _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")
    assert any(n.label == "router-01" for n in moscow.children)
    assert not any(n.node_type == "container" for n in moscow.children)


def test_fallback_to_parent_false_still_emits_fallback_label() -> None:
    host = make_host(
        "1",
        "router-01",
        inventory={"location": "Russia", "site_city": "Moscow", "tag": ""},
    )
    grouping = _grouping_with_fallback(
        ("location", False),
        ("site_city", False),
        ("tag", False),
    )
    tree = build_tree([host], grouping, _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")
    assert any(n.label == "Unknown" for n in moscow.children)


def test_fallback_to_parent_mixed_hosts() -> None:
    hosts = [
        make_host(
            "1",
            "vm-01",
            inventory={"location": "Russia", "site_city": "Moscow", "tag": "hyp-mos-00"},
        ),
        make_host(
            "2", "router-01", inventory={"location": "Russia", "site_city": "Moscow", "tag": ""}
        ),
    ]
    grouping = _grouping_with_fallback(
        ("location", False),
        ("site_city", False),
        ("tag", True),
    )
    tree = build_tree(hosts, grouping, _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")
    child_labels = {n.label for n in moscow.children}
    assert "hyp-mos-00" in child_labels
    assert "router-01" in child_labels


# ─── New cloud connectivity tests ─────────────────────────────────────────────


def _all_nodes(root: HierarchyNode) -> list[HierarchyNode]:
    result = [root]
    for child in root.children:
        result.extend(_all_nodes(child))
    return result


def test_internet_cloud_created_per_gateway() -> None:
    hosts = [
        make_host(
            "1",
            "router-msk",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            link_in_item_id="101",
            link_out_item_id="102",
        )
    ]
    tree = build_tree(hosts, _grouping("location", "site_city"), _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")
    internet_nodes = [n for n in moscow.children if n.node_type == "internet"]
    assert len(internet_nodes) == 1
    assert internet_nodes[0].label == "Internet"


def test_internet_cloud_created_per_hypervisor() -> None:
    hosts = [
        make_host(
            "1",
            "hyp-mos-00",
            is_hypervisor=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            link_in_item_id="201",
            link_out_item_id="202",
        )
    ]
    tree = build_tree(hosts, _grouping("location", "site_city"), _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")
    internet_nodes = [n for n in moscow.children if n.node_type == "internet"]
    assert len(internet_nodes) == 1


def test_no_direct_peer_to_peer_links() -> None:
    hosts = [
        make_host(
            "1",
            "router-msk",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            macros={"{$AUTOMAP_PEER}": "router-fra"},
        ),
        make_host(
            "2",
            "router-fra",
            is_gateway=True,
            inventory={"location": "Germany", "site_city": "Frankfurt"},
        ),
    ]
    tree = build_tree(hosts, _grouping("location", "site_city"), _conn())
    peer_link_ids = {frozenset([lnk.source_id, lnk.target_id]) for lnk in tree.links}
    assert frozenset(["host:1", "host:2"]) not in peer_link_ids


def test_internet_link_lca_is_parent_container() -> None:
    hosts = [
        make_host(
            "1",
            "router-msk",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            link_in_item_id="101",
            link_out_item_id="102",
        )
    ]
    tree = build_tree(hosts, _grouping("location", "site_city"), _conn())
    internet_links = [lnk for lnk in tree.links if "internet" in lnk.target_id]
    assert len(internet_links) == 1
    assert internet_links[0].lca_node_id == "root/Russia/Moscow"


def test_outer_router_links_to_hyp_containers_not_city_localnet() -> None:
    # Two hyp containers → outer router links directly to each hyp container at city
    # level; no city-level localnet cloud is created (localnet lives inside each hyp block).
    hosts = [
        make_host(
            "1",
            "router-msk",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            host_networks=["10.0.1.0/24"],
            lan_in_item_id="201",
            lan_out_item_id="202",
        ),
        make_host(
            "2",
            "vm-msk-00-00",
            host_type="vm",
            inventory={"location": "Russia", "site_city": "Moscow", "tag": "hyp-mos-00"},
            host_networks=["10.0.1.0/24"],
        ),
        make_host(
            "3",
            "vm-msk-01-00",
            host_type="vm",
            inventory={"location": "Russia", "site_city": "Moscow", "tag": "hyp-mos-01"},
            host_networks=["10.0.1.0/24"],
        ),
    ]
    grouping = _grouping_with_fallback(("location", False), ("site_city", False), ("tag", True))
    tree = build_tree(hosts, grouping, _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")
    # No city-level localnet clouds
    assert not any(n.node_type == "localnet" for n in moscow.children)
    # Router links to both hyp containers at city level with LAN item IDs
    hyp_links = [
        lnk
        for lnk in tree.links
        if lnk.source_id == "host:1"
        and lnk.lca_node_id == moscow.id
        and lnk.target_id.startswith("root/Russia/Moscow/")
    ]
    assert len(hyp_links) == 2
    assert all(lnk.in_item_id == "201" for lnk in hyp_links)


def test_standalone_router_subnet_creates_city_localnet() -> None:
    # Router with explicit host_networks but no hyp containers → city-level localnet cloud.
    hosts = [
        make_host(
            "1",
            "router-msk",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            host_networks=["10.0.1.0/24"],
            lan_in_item_id="201",
            lan_out_item_id="202",
        ),
    ]
    grouping = _grouping_with_fallback(("location", False), ("site_city", False), ("tag", True))
    tree = build_tree(hosts, grouping, _conn())
    localnet_links = [lnk for lnk in tree.links if "localnet" in lnk.target_id]
    assert len(localnet_links) == 1
    assert localnet_links[0].in_item_id == "201"
    assert localnet_links[0].out_item_id == "202"


def test_inner_router_moved_into_single_hyp_container() -> None:
    # Single subnet, single hyp container → router moves inside the hyp block (no ref).
    hosts = [
        make_host(
            "1",
            "router-msk",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            host_networks=["10.0.1.0/24"],
            lan_in_item_id="201",
            lan_out_item_id="202",
        ),
        make_host(
            "2",
            "hyp-mos-00",
            is_hypervisor=True,
            inventory={"location": "Russia", "site_city": "Moscow", "tag": ""},
            host_networks=["10.0.1.0/24"],
        ),
        make_host(
            "3",
            "vm-msk-00-00",
            host_type="vm",
            inventory={"location": "Russia", "site_city": "Moscow", "tag": "hyp-mos-00"},
            host_networks=["10.0.1.0/24"],
            link_in_item_id="301",
            link_out_item_id="302",
        ),
    ]
    grouping = _grouping_with_fallback(("location", False), ("site_city", False), ("tag", True))
    tree = build_tree(hosts, grouping, _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")
    hyp_container = next(
        n for n in moscow.children if n.node_type == "container" and n.label == "hyp-mos-00"
    )
    # Real router inside hyp, no ref
    gateway_nodes = [n for n in hyp_container.children if n.node_type == "gateway"]
    assert len(gateway_nodes) == 1
    assert not gateway_nodes[0].metadata.get("is_ref")
    # Router label includes LAN IP
    assert "10.0.1.1" in gateway_nodes[0].label
    # No router_ref in hyp container
    ref_nodes = [n for n in hyp_container.children if n.metadata.get("is_ref")]
    assert len(ref_nodes) == 0


def test_router_ref_created_for_multi_hyp_container() -> None:
    # Same subnet, two hyp containers → outer router stays at city level, ref in each hyp.
    hosts = [
        make_host(
            "1",
            "router-msk",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            host_networks=["10.0.1.0/24"],
            lan_in_item_id="201",
            lan_out_item_id="202",
        ),
        make_host(
            "3",
            "vm-msk-00-00",
            host_type="vm",
            inventory={"location": "Russia", "site_city": "Moscow", "tag": "hyp-mos-00"},
            host_networks=["10.0.1.0/24"],
            link_in_item_id="301",
            link_out_item_id="302",
        ),
        make_host(
            "4",
            "vm-msk-01-00",
            host_type="vm",
            inventory={"location": "Russia", "site_city": "Moscow", "tag": "hyp-mos-01"},
            host_networks=["10.0.1.0/24"],
            link_in_item_id="401",
            link_out_item_id="402",
        ),
    ]
    grouping = _grouping_with_fallback(("location", False), ("site_city", False), ("tag", True))
    tree = build_tree(hosts, grouping, _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")

    def _hyp(label: str) -> HierarchyNode:
        return next(n for n in moscow.children if n.node_type == "container" and n.label == label)

    hyp00 = _hyp("hyp-mos-00")
    hyp01 = _hyp("hyp-mos-01")
    ref00 = [n for n in hyp00.children if n.metadata.get("is_ref")]
    ref01 = [n for n in hyp01.children if n.metadata.get("is_ref")]
    assert len(ref00) == 1 and ref00[0].node_type == "gateway"
    assert len(ref01) == 1 and ref01[0].node_type == "gateway"


def test_vm_linked_to_localnet_in_hypervisor_container() -> None:
    hosts = [
        make_host(
            "1",
            "router-msk",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
            host_networks=["10.0.1.0/24"],
            lan_in_item_id="201",
            lan_out_item_id="202",
        ),
        make_host(
            "3",
            "vm-msk-00-00",
            host_type="vm",
            inventory={"location": "Russia", "site_city": "Moscow", "tag": "hyp-mos-00"},
            host_networks=["10.0.1.0/24"],
            link_in_item_id="301",
            link_out_item_id="302",
        ),
    ]
    grouping = _grouping_with_fallback(("location", False), ("site_city", False), ("tag", True))
    tree = build_tree(hosts, grouping, _conn())
    vm_links = [
        lnk for lnk in tree.links if lnk.source_id == "host:3" and "localnet" in lnk.target_id
    ]
    assert len(vm_links) == 1
    assert vm_links[0].in_item_id == "301"


def test_internet_cloud_shared_per_city_container() -> None:
    """Two gateways in the same city share one internet cloud node."""
    hosts = [
        make_host(
            "1",
            "router-msk-00",
            is_gateway=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
        ),
        make_host(
            "2",
            "hyp-mos-00",
            is_hypervisor=True,
            inventory={"location": "Russia", "site_city": "Moscow"},
        ),
    ]
    tree = build_tree(hosts, _grouping("location", "site_city"), _conn())
    russia = next(n for n in tree.root.children if n.label == "Russia")
    moscow = next(n for n in russia.children if n.label == "Moscow")
    internet_nodes = [n for n in moscow.children if n.node_type == "internet"]
    assert len(internet_nodes) == 1
