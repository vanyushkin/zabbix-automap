"""localnet.placement — create localnet clouds inside subnet containers.

For every container that holds **at least two** VM children, this rule
materialises a single ``NodeType.LOCALNET`` cloud beneath that container and
links every VM into it (``LabelPlacement.NODE`` — the speed label rides on the
VM element, not on the link line). Containers with only one VM are skipped
so a single-host subnet doesn't grow a cloud just for visual weight.

If ``router.inner_placement`` previously moved an inner router into the same
container, the router is also linked to the localnet, but with
``LabelPlacement.LINK_LINE`` so its throughput label sits on the link.

Replaces Pass 3 of the legacy ``builder/graph.py`` (lines 302-374). Per-link
metrics and ``lca_node_id`` are intentionally left empty here;
``TopologyEngine.finalize_links`` resolves them after all rules run.
"""

from __future__ import annotations

from pydantic import BaseModel

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    LabelPlacement,
    NodeMetadata,
    NodeType,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class LocalnetPlacementParams(BaseModel):
    """YAML-configurable knobs for the localnet.placement rule."""

    vm_role: str = "vm"
    gateway_role: str = "router"


class LocalnetPlacementRule:
    """Create a localnet cloud per subnet container (≥2 VMs) and wire VM/router links."""

    name: str = "localnet.placement"
    priority: int = 230
    description: str = (
        "Create a localnet cloud inside each subnet container holding >=2 VMs; "
        "link all VMs (LabelPlacement.NODE) and any inner router "
        "(LabelPlacement.LINK_LINE) to it; single-VM subnets are skipped"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        """Return True if any host matches this rule's predicate."""
        cfg = LocalnetPlacementParams()
        return any(h.role is not None and h.role.value == cfg.vm_role for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        """Add a localnet cloud under each container with >=2 VMs; link VMs and inner routers."""
        cfg = coerce_params(params, LocalnetPlacementParams, self.name)

        for container in ctx.find_nodes(node_type=NodeType.CONTAINER):
            vms_in_container: list[HierarchyNode] = []
            inner_routers_in_container: list[HierarchyNode] = []

            for child in container.children:
                host = child.metadata.host
                if host is None or host.role is None:
                    continue
                role = host.role.value
                if role == cfg.vm_role:
                    vms_in_container.append(child)
                elif role == cfg.gateway_role:
                    inner_routers_in_container.append(child)

            if len(vms_in_container) < 2:
                continue

            first_vm_host = vms_in_container[0].metadata.host
            # Filter above guarantees ``host`` is set for every VM; this assert
            # narrows the optional type for mypy without suppressions.
            assert first_vm_host is not None
            networks = first_vm_host.networks.value
            if not networks:
                continue
            subnet = networks[0]

            cloud_id = f"localnet:{container.id}"
            cloud = HierarchyNode(
                id=cloud_id,
                label=f"localnet\n{subnet}",
                node_type=NodeType.LOCALNET,
                metadata=NodeMetadata(
                    kind="subnet_localnet",
                    extra={"subnet": subnet},
                ),
            )
            ctx.add_node(cloud, container.id)

            for vm in vms_in_container:
                ctx.add_link(
                    source_id=vm.id,
                    target_id=cloud_id,
                    label_placement=LabelPlacement.NODE,
                )
            for router in inner_routers_in_container:
                ctx.add_link(
                    source_id=router.id,
                    target_id=cloud_id,
                    label_placement=LabelPlacement.LINK_LINE,
                )
