"""router.subnet_references — direct router→localnet links per subnet.

For each subnet sub-container that holds a localnet cloud (created earlier by
``localnet.placement``), this rule wires a DIRECT link from every OUTER router
that serves the subnet to the cloud. "Outer" means the router is not already
a direct child of the subnet container — single-subnet routers that
``router.inner_placement`` moved INTO the container are skipped because
``localnet.placement`` already linked them.

Architectural rule: routers exist only at city level. Even when they serve
private hypervisor networks, the link from the private-network localnet to
the city-level router is drawn DIRECTLY, without a REFERENCE duplicate
inside the subnet container. ``LabelPlacement.LINK_LINE`` ensures
``metric_stamping`` can stamp LAN-side throughput refs onto the link.

The rule name is historic — earlier revisions materialised
``NodeType.REFERENCE`` copies inside the subnet, hence the ``_references``
suffix. The reference indirection was removed once the architecture made
the city-level router the canonical visual anchor for every link it owns.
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
    tenant_ancestor_kind: str = "city"


class RouterSubnetReferencesRule:
    """Link outer (city-level) routers directly to each subnet's localnet cloud."""

    name: str = "router.subnet_references"
    priority: int = 240
    description: str = (
        "Inside each subnet sub-container with a localnet cloud, link the "
        "OUTER (city-level) router that serves the subnet directly to the "
        "localnet cloud"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        """Return True if any host matches this rule's predicate."""
        cfg = RouterSubnetReferencesParams()
        return any(h.role is not None and h.role.value == cfg.gateway_role for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        """Link each city-level router directly to the localnet cloud of every subnet it serves."""
        cfg = coerce_params(params, RouterSubnetReferencesParams, self.name)

        for container in ctx.find_nodes(node_type=NodeType.CONTAINER):
            cloud_id = f"localnet:{container.id}"
            if ctx.get_node(cloud_id) is None:
                continue

            subnet = self._subnet_of_container(container)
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
                # Cross-city safety: when two cities use the same /24, only
                # the city-local router should be linked to the subnet.
                if not self._shares_ancestor(
                    ctx, router_node_id, container.id, cfg.tenant_ancestor_kind
                ):
                    continue

                ctx.add_link(
                    source_id=router_node_id,
                    target_id=cloud_id,
                    label_placement=LabelPlacement.LINK_LINE,
                )

    @staticmethod
    def _shares_ancestor(
        ctx: TopologyContext,
        node_id_a: str,
        node_id_b: str,
        ancestor_kind: str,
    ) -> bool:
        """True iff ``a`` and ``b`` share at least one ancestor with the given
        kind. When neither node has any ancestor of that kind, returns True
        so single-tenant deployments without city-level grouping behave
        identically to the pre-check shape."""
        a = RouterSubnetReferencesRule._ancestors_with_kind(ctx, node_id_a, ancestor_kind)
        b = RouterSubnetReferencesRule._ancestors_with_kind(ctx, node_id_b, ancestor_kind)
        if not a and not b:
            return True
        return bool(a & b)

    @staticmethod
    def _ancestors_with_kind(ctx: TopologyContext, node_id: str, ancestor_kind: str) -> set[str]:
        found: set[str] = set()
        parent = ctx.parent_of(node_id)
        while parent is not None and parent.id != "root":
            if parent.metadata.kind == ancestor_kind:
                found.add(parent.id)
            parent = ctx.parent_of(parent.id)
        return found

    def _subnet_of_container(self, container: HierarchyNode) -> str | None:
        """Return the subnet served by ``container`` based on metadata.extra.

        Reads the subnet from ``container.metadata.extra["subnet"]`` (set by
        ``hypervisor.subnet_subblocks``). Returns None when the container is
        not a subnet sub-block.
        """
        if container.metadata.kind != "subnet_subblock":
            return None
        return container.metadata.extra.get("subnet")
