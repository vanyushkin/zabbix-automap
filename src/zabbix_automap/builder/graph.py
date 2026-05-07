from __future__ import annotations

from zabbix_automap.builder.strategies.base import GroupingStrategy
from zabbix_automap.builder.strategies.hostgroup import HostGroupStrategy
from zabbix_automap.builder.strategies.inventory import InventoryStrategy
from zabbix_automap.config.schema import ConnectivityConfig, GroupingConfig
from zabbix_automap.models import HierarchyNode, HierarchyTree, NodeType, RawHost, TopologyLink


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


def _find_parent(root: HierarchyNode, node_id: str) -> HierarchyNode | None:
    """Return the direct parent of node_id in the tree, or None."""
    if any(c.id == node_id for c in root.children):
        return root
    for child in root.children:
        result = _find_parent(child, node_id)
        if result is not None:
            return result
    return None


def _get_or_create_cloud(
    parent: HierarchyNode, node_id: str, label: str, node_type: NodeType
) -> HierarchyNode:
    """Find or create a cloud node (internet/localnet) as a direct child of parent."""
    for child in parent.children:
        if child.id == node_id:
            return child
    cloud = HierarchyNode(id=node_id, label=label, node_type=node_type)
    parent.children.append(cloud)
    return cloud


def _get_or_create_ref(
    parent: HierarchyNode, source_node: HierarchyNode, raw_host: RawHost
) -> HierarchyNode:
    """Create or return a reference copy of a gateway inside parent.
    id = "ref:{source_node.id}@{parent.id}"
    metadata = {"raw_host": raw_host, "is_ref": True}
    """
    ref_id = f"ref:{source_node.id}@{parent.id}"
    for child in parent.children:
        if child.id == ref_id:
            return child
    ref = HierarchyNode(
        id=ref_id,
        label=source_node.label,
        node_type="gateway",
        metadata={"raw_host": raw_host, "is_ref": True},
    )
    parent.children.append(ref)
    return ref


def _vm_raw_host(child: HierarchyNode) -> RawHost | None:
    """Return the RawHost if child is a VM host node, else None."""
    raw = child.metadata.get("raw_host")
    if isinstance(raw, RawHost) and raw.host_type == "vm":
        return raw
    return None


def _iter_containers(node: HierarchyNode) -> list[HierarchyNode]:
    result: list[HierarchyNode] = []
    for child in node.children:
        if child.node_type == "container":
            result.append(child)
            result.extend(_iter_containers(child))
    return result


def build_tree(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    hosts: list[RawHost],
    grouping: GroupingConfig,
    connectivity: ConnectivityConfig,
) -> HierarchyTree:
    strategy = _make_strategy(grouping)
    root = HierarchyNode(id="root", label="Network", node_type="container")

    hostname_to_node: dict[str, HierarchyNode] = {}
    city_to_hypervisors: dict[str, list[RawHost]] = {}
    subnet_to_hyp_container: dict[str, HierarchyNode] = {}

    # Initial placement: build tree and populate pre-build indices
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

        city = host.inventory.get("site_city", "")
        if host.is_hypervisor:
            city_to_hypervisors.setdefault(city, []).append(host)
        if host.host_type == "vm" and host.host_networks:
            subnet_to_hyp_container[host.host_networks[0]] = container

    links: list[TopologyLink] = []
    subnet_to_router: dict[str, tuple[HierarchyNode, RawHost]] = {}

    # Pass 1: Internet cloud links for routers and hypervisors
    if connectivity.internet_node:
        for host in hosts:
            if not host.is_gateway and not host.is_hypervisor:
                continue
            host_node = hostname_to_node.get(host.hostname)
            if host_node is None:
                continue
            parent = _find_parent(root, host_node.id)
            if parent is None:
                continue
            internet_cloud = _get_or_create_cloud(
                parent, f"internet@{parent.id}", "Internet", "internet"
            )
            links.append(
                TopologyLink(
                    source_id=host_node.id,
                    target_id=internet_cloud.id,
                    in_item_id=host.link_in_item_id,
                    out_item_id=host.link_out_item_id,
                    lca_node_id=parent.id,
                )
            )

    # Pass 2: Localnet cloud at city level (for routers)
    if connectivity.localnet_node:
        for host in hosts:
            if not host.is_gateway:
                continue
            host_node = hostname_to_node.get(host.hostname)
            if host_node is None:
                continue
            city_container = _find_parent(root, host_node.id)
            if city_container is None:
                continue
            city = host.inventory.get("site_city", "")
            served_subnets = host.host_networks or [
                s for hyp in city_to_hypervisors.get(city, []) for s in hyp.host_networks
            ]
            for subnet in served_subnets:
                subnet_to_router[subnet] = (host_node, host)
                localnet_city = _get_or_create_cloud(
                    city_container,
                    f"localnet:{subnet}@{city_container.id}",
                    f"localnet\n{subnet}",
                    "localnet",
                )
                links.append(
                    TopologyLink(
                        source_id=host_node.id,
                        target_id=localnet_city.id,
                        in_item_id=host.lan_in_item_id,
                        out_item_id=host.lan_out_item_id,
                        lca_node_id=city_container.id,
                    )
                )
                hyp_container = subnet_to_hyp_container.get(subnet)
                if hyp_container is not None:
                    links.append(
                        TopologyLink(
                            source_id=localnet_city.id,
                            target_id=hyp_container.id,
                            in_item_id="",
                            out_item_id="",
                            lca_node_id=city_container.id,
                        )
                    )

    # Pass 3: Localnet + router ref inside hypervisor containers
    if connectivity.localnet_node:
        for container in _iter_containers(root):
            vm_pairs: list[tuple[HierarchyNode, RawHost]] = [
                (c, raw)
                for c in container.children
                if c.node_type in ("host", "gateway")
                for raw in (_vm_raw_host(c),)
                if raw is not None
            ]
            if not vm_pairs:
                continue
            first_vm_host = vm_pairs[0][1]
            if not first_vm_host.host_networks:
                continue
            subnet = first_vm_host.host_networks[0]
            router_entry = subnet_to_router.get(subnet)
            if router_entry is None:
                continue
            router_node, router_raw_host = router_entry
            localnet_hyp = _get_or_create_cloud(
                container,
                f"localnet:{subnet}@{container.id}",
                f"localnet\n{subnet}",
                "localnet",
            )
            router_ref = _get_or_create_ref(container, router_node, router_raw_host)
            links.append(
                TopologyLink(
                    source_id=router_ref.id,
                    target_id=localnet_hyp.id,
                    in_item_id=router_raw_host.lan_in_item_id,
                    out_item_id=router_raw_host.lan_out_item_id,
                    lca_node_id=container.id,
                )
            )
            for vm_child, vm_host in vm_pairs:
                links.append(
                    TopologyLink(
                        source_id=vm_child.id,
                        target_id=localnet_hyp.id,
                        in_item_id=vm_host.link_in_item_id,
                        out_item_id=vm_host.link_out_item_id,
                        lca_node_id=container.id,
                    )
                )

    return HierarchyTree(root=root, links=links)
