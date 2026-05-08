"""Topology rules registry.

Each entry maps a stable rule name to a :class:`RuleSpec` carrying both the
rule class and the pydantic params model. Adding a new rule = one new file
plus one new entry here. The pipeline reads both classes from a single
lookup so the params dispatch is no longer duplicated in
``Pipeline._make_rule_entry``.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel

from zabbix_automap.topology.rules.base import TopologyRule
from zabbix_automap.topology.rules.dedicated_servers import (
    DedicatedServersParams,
    DedicatedServersRule,
)
from zabbix_automap.topology.rules.host_metric_stamping import (
    HostMetricStampingParams,
    HostMetricStampingRule,
)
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
from zabbix_automap.topology.rules.metric_stamping import (
    MetricStampingParams,
    MetricStampingRule,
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
from zabbix_automap.topology.rules.vpn_localnet_links import (
    VpnLocalnetLinksParams,
    VpnLocalnetLinksRule,
)


@dataclass(frozen=True)
class RuleSpec:
    """A registered rule + its pydantic Params class."""

    rule_cls: type[TopologyRule]
    params_cls: type[BaseModel]


RULES: dict[str, RuleSpec] = {
    "initial_placement": RuleSpec(InitialPlacementRule, InitialPlacementParams),
    "dedicated_servers": RuleSpec(DedicatedServersRule, DedicatedServersParams),
    "hypervisor.subnet_subblocks": RuleSpec(
        HypervisorSubnetSubblocksRule, HypervisorSubnetSubblocksParams
    ),
    "router.inner_placement": RuleSpec(RouterInnerPlacementRule, RouterInnerPlacementParams),
    "internet.clouds": RuleSpec(InternetCloudsRule, InternetCloudsParams),
    "internet.peer_links": RuleSpec(InternetPeerLinksRule, InternetPeerLinksParams),
    "router.outer_connectivity": RuleSpec(
        RouterOuterConnectivityRule, RouterOuterConnectivityParams
    ),
    "localnet.placement": RuleSpec(LocalnetPlacementRule, LocalnetPlacementParams),
    "router.subnet_references": RuleSpec(RouterSubnetReferencesRule, RouterSubnetReferencesParams),
    "vpn_localnet_links": RuleSpec(VpnLocalnetLinksRule, VpnLocalnetLinksParams),
    "metric_stamping": RuleSpec(MetricStampingRule, MetricStampingParams),
    "host_metric_stamping": RuleSpec(HostMetricStampingRule, HostMetricStampingParams),
}

__all__ = [
    "RULES",
    "RuleSpec",
    "DedicatedServersParams",
    "DedicatedServersRule",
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
    "VpnLocalnetLinksParams",
    "VpnLocalnetLinksRule",
    "MetricStampingParams",
    "MetricStampingRule",
    "HostMetricStampingParams",
    "HostMetricStampingRule",
    "TopologyRule",
]
