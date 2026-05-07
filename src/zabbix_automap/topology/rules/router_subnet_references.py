"""router.subnet_references — REFERENCE copies of outer routers per subnet.

For each subnet sub-container that holds a localnet cloud (created earlier by
``localnet.placement``), this rule materialises a ``NodeType.REFERENCE`` copy of
every OUTER router that serves the subnet, and links the reference to the
localnet cloud with ``LabelPlacement.LINK_LINE`` (router→cloud convention).

"Outer" means the router is not already a direct child of the subnet
container — single-subnet routers that ``router.inner_placement`` moved INTO
the container are skipped because ``localnet.placement`` already linked them.

This makes per-subnet drill-down maps show "the router connects here" even
when the actual router host lives at city level. Replaces the interleaved
ref-creation logic from Pass 3 of the legacy ``builder/graph.py``.
"""

from __future__ import annotations

from pydantic import BaseModel

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    LabelPlacement,
    NodeType,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class RouterSubnetReferencesParams(BaseModel):
    """YAML-configurable knobs for the router.subnet_references rule."""

    gateway_role: str = "router"
    vm_role: str = "vm"


class RouterSubnetReferencesRule:
    """Mirror outer routers as REFERENCE nodes inside each served subnet container."""

    name: str = "router.subnet_references"
    priority: int = 240
    description: str = (
        "Inside each subnet sub-container with a localnet cloud, create a "
        "REFERENCE copy of any OUTER router that serves the subnet, and link "
        "the reference to the localnet cloud"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        cfg = RouterSubnetReferencesParams()
        return any(h.role is not None and h.role.value == cfg.gateway_role for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        cfg = coerce_params(params, RouterSubnetReferencesParams, self.name)

        for container in ctx.find_nodes(node_type=NodeType.CONTAINER):
            cloud_id = f"localnet:{container.id}"
            if ctx.get_node(cloud_id) is None:
                continue

            subnet = self._subnet_of_container(container, cfg.vm_role)
            if subnet is None:
                continue

            inner_router_node_ids = {
                child.id
                for child in container.children
                if child.metadata.host is not None
                and child.metadata.host.role is not None
                and child.metadata.host.role.value == cfg.gateway_role
            }

            for router_host in ctx.hosts:
                if router_host.role is None or router_host.role.value != cfg.gateway_role:
                    continue
                if subnet not in router_host.networks.value:
                    continue
                router_node_id = f"host:{router_host.raw.host_id}"
                if router_node_id in inner_router_node_ids:
                    continue
                if ctx.get_node(router_node_id) is None:
                    continue

                ref = ctx.create_reference(
                    source_id=router_node_id,
                    parent_id=container.id,
                )
                ctx.add_link(
                    source_id=ref.id,
                    target_id=cloud_id,
                    label_placement=LabelPlacement.LINK_LINE,
                )

    def _subnet_of_container(self, container: HierarchyNode, vm_role: str) -> str | None:
        """Return the subnet served by ``container`` (first VM child's first network)."""
        for child in container.children:
            host = child.metadata.host
            if host is None or host.role is None:
                continue
            if host.role.value != vm_role:
                continue
            if not host.networks.value:
                continue
            return host.networks.value[0]
        return None
