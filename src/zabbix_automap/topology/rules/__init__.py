"""Topology rules registry. Built-in rules will register themselves here in
Tasks 4.4-4.11. Custom rules are added via the same dict."""

from zabbix_automap.topology.rules.base import TopologyRule
from zabbix_automap.topology.rules.hypervisor_subnet_subblocks import (
    HypervisorSubnetSubblocksParams,
    HypervisorSubnetSubblocksRule,
)
from zabbix_automap.topology.rules.initial_placement import (
    InitialPlacementParams,
    InitialPlacementRule,
)
from zabbix_automap.topology.rules.router_inner_placement import (
    RouterInnerPlacementParams,
    RouterInnerPlacementRule,
)

RULES: dict[str, type[TopologyRule]] = {
    "initial_placement": InitialPlacementRule,
    "hypervisor.subnet_subblocks": HypervisorSubnetSubblocksRule,
    "router.inner_placement": RouterInnerPlacementRule,
}

__all__ = [
    "RULES",
    "HypervisorSubnetSubblocksParams",
    "HypervisorSubnetSubblocksRule",
    "InitialPlacementParams",
    "InitialPlacementRule",
    "RouterInnerPlacementParams",
    "RouterInnerPlacementRule",
    "TopologyRule",
]
