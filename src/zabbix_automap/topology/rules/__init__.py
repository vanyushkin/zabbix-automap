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
from zabbix_automap.topology.rules.internet_clouds import (
    InternetCloudsParams,
    InternetCloudsRule,
)
from zabbix_automap.topology.rules.internet_peer_links import (
    InternetPeerLinksParams,
    InternetPeerLinksRule,
)
from zabbix_automap.topology.rules.localnet_placement import (
    LocalnetPlacementParams,
    LocalnetPlacementRule,
)
from zabbix_automap.topology.rules.router_inner_placement import (
    RouterInnerPlacementParams,
    RouterInnerPlacementRule,
)
from zabbix_automap.topology.rules.router_outer_connectivity import (
    RouterOuterConnectivityParams,
    RouterOuterConnectivityRule,
)
from zabbix_automap.topology.rules.router_subnet_references import (
    RouterSubnetReferencesParams,
    RouterSubnetReferencesRule,
)

RULES: dict[str, type[TopologyRule]] = {
    "initial_placement": InitialPlacementRule,
    "hypervisor.subnet_subblocks": HypervisorSubnetSubblocksRule,
    "router.inner_placement": RouterInnerPlacementRule,
    "internet.clouds": InternetCloudsRule,
    "internet.peer_links": InternetPeerLinksRule,
    "router.outer_connectivity": RouterOuterConnectivityRule,
    "localnet.placement": LocalnetPlacementRule,
    "router.subnet_references": RouterSubnetReferencesRule,
}

__all__ = [
    "RULES",
    "HypervisorSubnetSubblocksParams",
    "HypervisorSubnetSubblocksRule",
    "InitialPlacementParams",
    "InitialPlacementRule",
    "InternetCloudsParams",
    "InternetCloudsRule",
    "InternetPeerLinksParams",
    "InternetPeerLinksRule",
    "LocalnetPlacementParams",
    "LocalnetPlacementRule",
    "RouterInnerPlacementParams",
    "RouterInnerPlacementRule",
    "RouterOuterConnectivityParams",
    "RouterOuterConnectivityRule",
    "RouterSubnetReferencesParams",
    "RouterSubnetReferencesRule",
    "TopologyRule",
]
