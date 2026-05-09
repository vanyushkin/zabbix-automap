"""hypervisor.subnet_subblocks — group VMs by their subnet inside parent containers.

After ``initial_placement`` places VMs in their hypervisor's container, this
rule inserts a per-subnet sub-container and moves each VM into it. Replaces
the ``inventory["alias"]==CIDR`` hack from the old ``builder/graph.py``.
"""

from __future__ import annotations

from pydantic import BaseModel

from zabbix_automap.contracts import EnrichedHost
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class HypervisorSubnetSubblocksParams(BaseModel):
    """YAML-configurable knobs for the hypervisor.subnet_subblocks rule."""

    vm_role: str = "vm"
    require_single_network: bool = True


class HypervisorSubnetSubblocksRule:
    """Move each single-network VM into a per-subnet sub-container."""

    name: str = "hypervisor.subnet_subblocks"
    priority: int = 100
    description: str = "Group VMs by their network into per-subnet sub-containers"

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        """Return True if any host matches this rule's predicate."""
        return any(h.role is not None and h.role.value == "vm" for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        """Insert a per-subnet sub-container under each VM's parent and reparent the VM into it."""
        cfg = coerce_params(params, HypervisorSubnetSubblocksParams, self.name)

        for host in ctx.hosts:
            if host.role is None or host.role.value != cfg.vm_role:
                continue

            networks = host.networks.value
            if len(networks) == 0:
                continue
            if cfg.require_single_network and len(networks) != 1:
                continue

            subnet = networks[0]
            vm_node_id = f"host:{host.raw.host_id}"
            vm_node = ctx.get_node(vm_node_id)
            if vm_node is None:
                # initial_placement should have created it; defensive skip.
                continue

            parent = ctx.parent_of(vm_node_id)
            if parent is None:
                continue

            subnet_container = ctx.ensure_container(parent.id, subnet, kind="subnet_subblock")
            subnet_container.metadata.extra["subnet"] = subnet
            ctx.move_node(vm_node_id, subnet_container.id)
