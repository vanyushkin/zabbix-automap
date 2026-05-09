"""router.inner_placement — move single-subnet routers into their hypervisor block.

For routers serving exactly one subnet AND where that subnet has exactly one
hypervisor sub-container holding VMs, MOVE the router into that subnet
sub-container. Replaces the inner-router move logic from the old
``builder/graph.py`` (lines 156-183).
"""

from __future__ import annotations

from pydantic import BaseModel

from zabbix_automap.contracts import EnrichedHost, HierarchyNode
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class RouterInnerPlacementParams(BaseModel):
    """YAML-configurable knobs for the router.inner_placement rule."""

    router_role: str = "router"
    vm_role: str = "vm"
    only_when_single_subnet: bool = True
    only_when_single_hyp_container: bool = True
    tenant_ancestor_kind: str = "city"


class RouterInnerPlacementRule:
    """Move routers serving a single subnet into the matching hypervisor block."""

    name: str = "router.inner_placement"
    priority: int = 110
    description: str = (
        "Move routers serving a single subnet into the matching hypervisor's "
        "subnet sub-container, when topology cleanly maps router->single hypervisor"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        """Return True if any host matches this rule's predicate."""
        return any(h.role is not None and h.role.value == "router" for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        """Move each single-subnet router into the matching hypervisor subnet sub-container."""
        cfg = coerce_params(params, RouterInnerPlacementParams, self.name)

        for router in ctx.hosts:
            if router.role is None or router.role.value != cfg.router_role:
                continue

            networks = router.networks.value
            if len(networks) == 0:
                continue
            if cfg.only_when_single_subnet and len(networks) != 1:
                continue

            subnet = networks[0]
            router_node_id = f"host:{router.raw.host_id}"
            router_node = ctx.get_node(router_node_id)
            if router_node is None:
                continue

            target_parents = self._collect_vm_parents(
                ctx, subnet, cfg.vm_role, router_node_id, cfg.tenant_ancestor_kind
            )

            if cfg.only_when_single_hyp_container and len(target_parents) != 1:
                continue
            if not target_parents:
                continue

            target = next(iter(target_parents.values()))

            ctx.move_node(router_node_id, target.id)

    def _collect_vm_parents(
        self,
        ctx: TopologyContext,
        subnet: str,
        vm_role: str,
        router_node_id: str,
        tenant_ancestor_kind: str,
    ) -> dict[str, HierarchyNode]:
        """Return the unique parent containers of VMs whose only network is ``subnet``.

        Cross-city safety: only VMs that share a tenant (city) ancestor with
        the router are considered. Two cities can legitimately use the same
        /24 — without this filter, the router from city A would be moved
        into city B's subnet sub-container, which then poisons every
        downstream rule that walks ``parent_of`` from the router (e.g.
        ``internet.clouds`` would create a third Internet cloud in city B
        labelled with city A's name).

        Keyed by node id — HierarchyNode is a non-frozen dataclass and therefore
        unhashable, so a dict is the simplest dedup container.
        """
        router_ancestors = self._ancestors_with_kind(ctx, router_node_id, tenant_ancestor_kind)
        result: dict[str, HierarchyNode] = {}
        for vm in ctx.hosts:
            if vm.role is None or vm.role.value != vm_role:
                continue
            if vm.networks.value != [subnet]:
                continue
            vm_node_id = f"host:{vm.raw.host_id}"
            parent = ctx.parent_of(vm_node_id)
            if parent is None:
                continue
            if not self._shares_ancestor_set(
                ctx, vm_node_id, router_ancestors, tenant_ancestor_kind
            ):
                continue
            if parent.id not in result:
                result[parent.id] = parent
        return result

    @staticmethod
    def _ancestors_with_kind(ctx: TopologyContext, node_id: str, ancestor_kind: str) -> set[str]:
        found: set[str] = set()
        parent = ctx.parent_of(node_id)
        while parent is not None and parent.id != "root":
            if parent.metadata.kind == ancestor_kind:
                found.add(parent.id)
            parent = ctx.parent_of(parent.id)
        return found

    @staticmethod
    def _shares_ancestor_set(
        ctx: TopologyContext,
        node_id: str,
        other_ancestors: set[str],
        ancestor_kind: str,
    ) -> bool:
        """True iff ``node_id``'s ancestors (of ``ancestor_kind``) intersect
        ``other_ancestors``. When neither side has any ancestor of that kind,
        returns True so single-tenant deployments behave identically to the
        pre-check shape."""
        own = RouterInnerPlacementRule._ancestors_with_kind(ctx, node_id, ancestor_kind)
        if not own and not other_ancestors:
            return True
        return bool(own & other_ancestors)
