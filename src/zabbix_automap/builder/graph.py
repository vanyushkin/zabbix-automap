from __future__ import annotations

from typing import cast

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
    """Create or return a reference copy of a gateway inside parent."""
    ref_id = f"ref:{source_node.id}@{parent.id}"
    for child in parent.children:
        if child.id == ref_id:
            return child
    ref = HierarchyNode(
        id=ref_id,
        label=source_node.label,
        node_type="gateway",
        metadata={"raw_host": raw_host, "is_ref": True, "source_node_id": source_node.id},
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


def _subnet_router_ip(subnet: str) -> str:
    """Return the .1 address for a CIDR subnet (e.g. '10.0.2.0/24' → '10.0.2.1')."""
    try:
        parts = subnet.split("/")[0].split(".")
        if len(parts) == 4:
            return f"{parts[0]}.{parts[1]}.{parts[2]}.1"
    except (ValueError, IndexError):
        pass
    return ""


def _unique_served_subnets(host: RawHost, city_hypervisors: list[RawHost]) -> list[str]:
    """Return deduplicated list of subnets this router serves."""
    raw = host.host_networks or [s for hyp in city_hypervisors for s in hyp.host_networks]
    return list(dict.fromkeys(raw))


def build_tree(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    hosts: list[RawHost],
    grouping: GroupingConfig,
    connectivity: ConnectivityConfig,
) -> HierarchyTree:
    strategy = _make_strategy(grouping)
    root = HierarchyNode(id="root", label="Network", node_type="container")

    hostname_to_node: dict[str, HierarchyNode] = {}
    city_to_hypervisors: dict[str, list[RawHost]] = {}
    # subnet → ONE hyp container (last written; used for city-level localnet→hyp link)
    subnet_to_hyp_container: dict[str, HierarchyNode] = {}
    # subnet → all unique hyp containers that hold VMs on that subnet
    subnet_to_unique_hyps: dict[str, list[HierarchyNode]] = {}

    # ── Initial placement ──────────────────────────────────────────────────────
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
            subnet = host.host_networks[0]
            subnet_to_hyp_container[subnet] = container
            if container not in subnet_to_unique_hyps.get(subnet, []):
                subnet_to_unique_hyps.setdefault(subnet, []).append(container)

    links: list[TopologyLink] = []
    # subnet → (gateway node, RawHost) for outer routers only
    subnet_to_router: dict[str, tuple[HierarchyNode, RawHost]] = {}

    # ── Determine "inner" routers ──────────────────────────────────────────────
    # A router is "inner" when it serves exactly one subnet AND exactly one hyp
    # container holds VMs on that subnet.  Inner routers are moved inside that
    # hyp container so the global map shows the router inside the hyp block.
    inner_router_ids: set[str] = set()

    if connectivity.localnet_node:
        for host in hosts:
            if not host.is_gateway:
                continue
            host_node = hostname_to_node.get(host.hostname)
            if host_node is None:
                continue
            city = host.inventory.get("site_city", "")
            unique_subnets = _unique_served_subnets(host, city_to_hypervisors.get(city, []))
            if len(unique_subnets) != 1:
                continue
            subnet = unique_subnets[0]
            unique_hyps = subnet_to_unique_hyps.get(subnet, [])
            if len(unique_hyps) != 1:
                continue
            hyp_container = unique_hyps[0]
            city_container = _find_parent(root, host_node.id)
            if city_container is None:
                continue
            # Move router from city into hyp block
            city_container.children.remove(host_node)
            hyp_container.children.append(host_node)
            inner_router_ids.add(host_node.id)
            # Label: append LAN IP
            lan_ip = _subnet_router_ip(subnet)
            if lan_ip:
                host_node.label += f"\n{lan_ip}"

    # ── Pass 1: Internet clouds ────────────────────────────────────────────────
    # Gateways and hypervisors always get internet clouds.
    # VMs with inventory["deployment_status"] == "internet_facing" also get internet clouds
    # (dual-homed servers with both a LAN and a public IP).
    # label_on_link=True only for gateways — their WAN speed shows on the link
    # line; VMs/hypervisors show speed in their own element label instead.
    host_to_internet_cloud: dict[str, HierarchyNode] = {}
    if connectivity.internet_node:
        for host in hosts:
            is_internet_facing = host.inventory.get("deployment_status") == "internet_facing"
            if not host.is_gateway and not host.is_hypervisor and not is_internet_facing:
                continue
            host_node = hostname_to_node.get(host.hostname)
            if host_node is None:
                continue
            # Place internet cloud in the same container as the host node
            parent = _find_parent(root, host_node.id)
            if parent is None:
                continue
            internet_cloud = _get_or_create_cloud(
                parent, f"internet@{parent.id}", "Internet", "internet"
            )
            host_to_internet_cloud[host.hostname] = internet_cloud
            links.append(
                TopologyLink(
                    source_id=host_node.id,
                    target_id=internet_cloud.id,
                    in_item_id=host.link_in_item_id,
                    out_item_id=host.link_out_item_id,
                    lca_node_id=parent.id,
                    label_on_link=host.is_gateway,
                )
            )

    # ── Pass 1b: Peer internet cloud links (global map only) ──────────────────
    if connectivity.internet_node:
        peer_prefix = connectivity.peer_macro.rstrip("}")
        seen_peer_pairs: set[frozenset[str]] = set()
        for host in hosts:
            if not host.is_gateway:
                continue
            peer_names = [v for k, v in host.macros.items() if k.startswith(peer_prefix) and v]
            for peer_name in peer_names:
                my_cloud = host_to_internet_cloud.get(host.hostname)
                peer_cloud = host_to_internet_cloud.get(peer_name)
                if my_cloud is None or peer_cloud is None:
                    continue
                if my_cloud.id == peer_cloud.id:
                    continue
                pair: frozenset[str] = frozenset([my_cloud.id, peer_cloud.id])
                if pair in seen_peer_pairs:
                    continue
                seen_peer_pairs.add(pair)
                links.append(
                    TopologyLink(
                        source_id=my_cloud.id,
                        target_id=peer_cloud.id,
                        in_item_id="",
                        out_item_id="",
                        lca_node_id="root",
                    )
                )

    # ── Pass 2: Outer router connectivity ─────────────────────────────────────
    # For each subnet the outer router serves:
    #   • If hyp containers exist on that subnet → link router → hyp container
    #     directly at city level (no city-level localnet cloud; the localnet
    #     lives inside the hyp block and is handled by Pass 3).
    #   • If no hyp containers → create a city-level localnet cloud and link
    #     the router to it (standalone router subnet, nothing else to connect).
    if connectivity.localnet_node:
        for host in hosts:
            if not host.is_gateway:
                continue
            host_node = hostname_to_node.get(host.hostname)
            if host_node is None or host_node.id in inner_router_ids:
                continue
            city_container = _find_parent(root, host_node.id)
            if city_container is None:
                continue
            city = host.inventory.get("site_city", "")
            unique_subnets = _unique_served_subnets(host, city_to_hypervisors.get(city, []))
            for subnet in unique_subnets:
                lan_ip = _subnet_router_ip(subnet)
                if lan_ip and lan_ip not in host_node.label:
                    host_node.label += f"\n{lan_ip}"
                subnet_to_router[subnet] = (host_node, host)
                hyp_containers = subnet_to_unique_hyps.get(subnet, [])
                if hyp_containers:
                    for hyp_container in hyp_containers:
                        links.append(
                            TopologyLink(
                                source_id=host_node.id,
                                target_id=hyp_container.id,
                                in_item_id=host.lan_in_item_id,
                                out_item_id=host.lan_out_item_id,
                                lca_node_id=city_container.id,
                                label_on_link=False,
                            )
                        )
                else:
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
                            label_on_link=True,  # router → cloud: show speed on link
                        )
                    )

    # ── Pass 3: Localnet + router inside hyp containers ────────────────────────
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

            localnet_hyp = _get_or_create_cloud(
                container,
                f"localnet:{subnet}@{container.id}",
                f"localnet\n{subnet}",
                "localnet",
            )

            # Check if the real router was moved into this container (inner router)
            inner_router = next(
                (
                    c
                    for c in container.children
                    if c.node_type == "gateway" and c.id in inner_router_ids
                ),
                None,
            )

            if inner_router is not None:
                router_raw_host = cast(RawHost, inner_router.metadata["raw_host"])
                links.append(
                    TopologyLink(
                        source_id=inner_router.id,
                        target_id=localnet_hyp.id,
                        in_item_id=router_raw_host.lan_in_item_id,
                        out_item_id=router_raw_host.lan_out_item_id,
                        lca_node_id=container.id,
                        label_on_link=True,  # inner router → localnet cloud
                    )
                )
            else:
                router_entry = subnet_to_router.get(subnet)
                if router_entry is not None:
                    router_node, router_raw_host = router_entry
                    router_ref = _get_or_create_ref(container, router_node, router_raw_host)
                    links.append(
                        TopologyLink(
                            source_id=router_ref.id,
                            target_id=localnet_hyp.id,
                            in_item_id=router_raw_host.lan_in_item_id,
                            out_item_id=router_raw_host.lan_out_item_id,
                            lca_node_id=container.id,
                            label_on_link=True,  # router ref → localnet cloud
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
                        label_on_link=False,  # VM → localnet: speed shown in VM label
                    )
                )

    return HierarchyTree(root=root, links=links)
