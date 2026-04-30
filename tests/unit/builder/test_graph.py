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


def _conn(**kwargs: Any) -> ConnectivityConfig:
    return ConnectivityConfig(**kwargs)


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


def test_peer_macro_creates_link() -> None:
    hosts = [
        make_host(
            "1",
            "router-msk",
            is_gateway=True,
            macros={"{$AUTOMAP_PEER}": "router-fra"},
            link_in_item_id="101",
            link_out_item_id="102",
        ),
        make_host(
            "2", "router-fra", is_gateway=True, link_in_item_id="201", link_out_item_id="202"
        ),
    ]
    tree = build_tree(hosts, _grouping("location"), _conn())
    assert len(tree.links) == 1
    link = tree.links[0]
    assert {link.source_id, link.target_id} == {"host:1", "host:2"}


def test_unresolved_peer_connects_to_internet() -> None:
    hosts = [make_host("1", "router-msk", is_gateway=True)]
    tree = build_tree(hosts, _grouping("location"), _conn(internet_node=True))
    assert len(tree.links) == 1
    assert tree.links[0].target_id == "internet"


def test_no_internet_node_when_disabled() -> None:
    hosts = [make_host("1", "router-msk", is_gateway=True)]
    tree = build_tree(hosts, _grouping("location"), _conn(internet_node=False))
    assert len(tree.links) == 0


def test_link_not_duplicated_for_reciprocal_peers() -> None:
    hosts = [
        make_host("1", "router-a", is_gateway=True, macros={"{$AUTOMAP_PEER}": "router-b"}),
        make_host("2", "router-b", is_gateway=True, macros={"{$AUTOMAP_PEER}": "router-a"}),
    ]
    tree = build_tree(hosts, _grouping("location"), _conn())
    assert len(tree.links) == 1


def test_fallback_peer_via_inventory() -> None:
    hosts = [
        make_host("1", "router-msk", is_gateway=True, inventory={"notes": "router-fra"}),
        make_host("2", "router-fra", is_gateway=True),
    ]
    conn = _conn(peer_inventory_field="notes")
    tree = build_tree(hosts, _grouping("location"), conn)
    assert len(tree.links) == 1


def test_multi_peer_gateway_creates_two_links() -> None:
    hosts = [
        make_host(
            "1",
            "router-spb",
            is_gateway=True,
            macros={
                "{$AUTOMAP_PEER}": "router-fra",
                "{$AUTOMAP_PEER_2}": "router-hub",
            },
            link_in_item_id="10",
            link_out_item_id="11",
        ),
        make_host("2", "router-fra", is_gateway=True),
        make_host("3", "router-hub", is_gateway=True),
    ]
    tree = build_tree(hosts, _grouping("location"), _conn())
    assert len(tree.links) == 2
    linked_ids = {frozenset([lnk.source_id, lnk.target_id]) for lnk in tree.links}
    assert frozenset(["host:1", "host:2"]) in linked_ids
    assert frozenset(["host:1", "host:3"]) in linked_ids


def test_transit_node_not_given_internet_link_when_targeted() -> None:
    """Transit router has no declared peer but is the target of two other gateways."""
    hosts = [
        make_host(
            "1",
            "router-spb",
            is_gateway=True,
            macros={"{$AUTOMAP_PEER}": "router-hub"},
        ),
        make_host(
            "2",
            "router-fra",
            is_gateway=True,
            macros={"{$AUTOMAP_PEER}": "router-hub"},
        ),
        make_host("3", "router-hub", is_gateway=True),
    ]
    tree = build_tree(hosts, _grouping("location"), _conn(internet_node=True))
    # two peer links; transit node router-hub must not have an internet link
    internet_links = [lnk for lnk in tree.links if lnk.target_id == "internet"]
    assert len(internet_links) == 0


def _grouping_with_fallback(*fields_and_flags: tuple[str, bool]) -> GroupingConfig:
    """Build GroupingConfig where each tuple is (field_name, fallback_to_parent)."""
    levels = [
        GroupingLevel(inventory_field=f, fallback_to_parent=flag) for f, flag in fields_and_flags
    ]
    return GroupingConfig(strategy="inventory", levels=levels, fallback_label="Unknown")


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
    # router-01 must be a direct child of Moscow
    assert any(n.label == "router-01" for n in moscow.children)
    # No container children (no "Unknown" or empty-label container)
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
