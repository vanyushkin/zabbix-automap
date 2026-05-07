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


class RouterInnerPlacementRule:
    """Move routers serving a single subnet into the matching hypervisor block."""

    name: str = "router.inner_placement"
    priority: int = 110
    description: str = (
        "Move routers serving a single subnet into the matching hypervisor's "
        "subnet sub-container, when topology cleanly maps router->single hypervisor"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        return any(h.role is not None and h.role.value == "router" for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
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
            target_parents = self._collect_vm_parents(ctx, subnet, cfg.vm_role)

            if cfg.only_when_single_hyp_container and len(target_parents) != 1:
                continue
            if not target_parents:
                continue

            target = next(iter(target_parents.values()))
            router_node_id = f"host:{router.raw.host_id}"
            router_node = ctx.get_node(router_node_id)
            if router_node is None:
                continue

            ctx.move_node(router_node_id, target.id)

    def _collect_vm_parents(
        self, ctx: TopologyContext, subnet: str, vm_role: str
    ) -> dict[str, HierarchyNode]:
        """Return the unique parent containers of VMs whose only network is ``subnet``.

        Keyed by node id — HierarchyNode is a non-frozen dataclass and therefore
        unhashable, so a dict is the simplest dedup container.
        """
        result: dict[str, HierarchyNode] = {}
        for vm in ctx.hosts:
            if vm.role is None or vm.role.value != vm_role:
                continue
            if vm.networks.value != [subnet]:
                continue
            vm_node_id = f"host:{vm.raw.host_id}"
            parent = ctx.parent_of(vm_node_id)
            if parent is not None and parent.id not in result:
                result[parent.id] = parent
        return result
