from __future__ import annotations

from zabbix_automap.builder.strategies.base import GroupingStrategy
from zabbix_automap.builder.strategies.hostgroup import HostGroupStrategy
from zabbix_automap.builder.strategies.inventory import InventoryStrategy
from zabbix_automap.config.schema import ConnectivityConfig, GroupingConfig
from zabbix_automap.models import HierarchyNode, HierarchyTree, RawHost, TopologyLink


def _make_strategy(config: GroupingConfig) -> GroupingStrategy:
    if config.strategy == "inventory":
        return InventoryStrategy(config)
    return HostGroupStrategy(config)


def _get_or_create_container(parent: HierarchyNode, label: str) -> HierarchyNode:
    for child in parent.children:
        if child.node_type == "container" and child.label == label:
            return child
    node = HierarchyNode(
        id=f"{parent.id}/{label}",
        label=label,
        node_type="container",
    )
    parent.children.append(node)
    return node


def _ancestors(root: HierarchyNode, target_id: str) -> list[HierarchyNode]:
    """Return path from root to target (inclusive), or [] if not found."""
    if root.id == target_id:
        return [root]
    for child in root.children:
        path = _ancestors(child, target_id)
        if path:
            return [root] + path
    return []


def _find_lca(root: HierarchyNode, id_a: str, id_b: str) -> HierarchyNode:
    path_a = _ancestors(root, id_a)
    path_b = _ancestors(root, id_b)
    set_b = {n.id for n in path_b}
    for node in reversed(path_a):
        if node.id in set_b:
            return node
    return root


def _resolve_peer_hostnames(host: RawHost, connectivity: ConnectivityConfig) -> list[str]:
    peers: list[str] = []
    primary = host.macros.get(connectivity.peer_macro)
    if primary:
        peers.append(primary)
    base = connectivity.peer_macro.rstrip("}")
    for i in range(2, 20):
        val = host.macros.get(f"{base}_{i}}}")
        if not val:
            break
        peers.append(val)
    if not peers and connectivity.peer_inventory_field:
        inv = host.inventory.get(connectivity.peer_inventory_field, "")
        if inv:
            peers.append(inv)
    return peers


def build_tree(
    hosts: list[RawHost],
    grouping: GroupingConfig,
    connectivity: ConnectivityConfig,
) -> HierarchyTree:
    strategy = _make_strategy(grouping)
    root = HierarchyNode(id="root", label="Network", node_type="container")
    internet = HierarchyNode(id="internet", label="Internet", node_type="internet")
    internet_added = False

    hostname_to_node: dict[str, HierarchyNode] = {}

    for host in hosts:
        path = strategy.get_path(host)
        container = root
        for segment in path:
            container = _get_or_create_container(container, segment)
        label = f"{host.display_name}\n{host.ip}" if host.ip else host.display_name
        node = HierarchyNode(
            id=f"host:{host.host_id}",
            label=label,
            node_type="gateway" if host.is_gateway else "host",
            metadata={"raw_host": host},
        )
        container.children.append(node)
        hostname_to_node[host.hostname] = node

    links: list[TopologyLink] = []
    seen_pairs: set[frozenset[str]] = set()
    # Track gateway node IDs that have a resolved peer connection (as source or target).
    # Gateways in this set do not need an internet fallback link.
    peer_connected: set[str] = set()

    # First pass: resolve all peer-to-peer links
    for host in hosts:
        if not host.is_gateway:
            continue
        source_node = hostname_to_node.get(host.hostname)
        if source_node is None:
            continue

        for peer_hostname in _resolve_peer_hostnames(host, connectivity):
            if peer_hostname not in hostname_to_node:
                continue
            target_node = hostname_to_node[peer_hostname]
            pair: frozenset[str] = frozenset([source_node.id, target_node.id])
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            peer_connected.add(source_node.id)
            peer_connected.add(target_node.id)
            lca = _find_lca(root, source_node.id, target_node.id)
            links.append(
                TopologyLink(
                    source_id=source_node.id,
                    target_id=target_node.id,
                    in_item_id=host.link_in_item_id,
                    out_item_id=host.link_out_item_id,
                    lca_node_id=lca.id,
                )
            )

    # Second pass: add internet links for gateways with no peer connection
    if connectivity.internet_node:
        for host in hosts:
            if not host.is_gateway:
                continue
            source_node = hostname_to_node.get(host.hostname)
            if source_node is None:
                continue
            if source_node.id in peer_connected:
                continue
            if not internet_added:
                root.children.append(internet)
                internet_added = True
            pair = frozenset([source_node.id, "internet"])
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            links.append(
                TopologyLink(
                    source_id=source_node.id,
                    target_id="internet",
                    in_item_id=host.link_in_item_id,
                    out_item_id=host.link_out_item_id,
                    lca_node_id="root",
                )
            )

    return HierarchyTree(root=root, links=links)
