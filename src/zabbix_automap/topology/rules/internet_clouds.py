"""internet.clouds — create per-host Internet cloud nodes + links.

After earlier rules have placed (and possibly moved) host nodes, this rule
attaches an Internet cloud sibling node and a link to it for every host that
participates in an internet-facing edge: gateways (e.g. routers), hypervisors,
and any host explicitly tagged via ``extras["internet_facing"]``.

Replaces the cloud/link logic from the old ``builder/graph.py`` (lines 184-216).
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    LabelPlacement,
    NodeMetadata,
    NodeType,
)
from zabbix_automap.contracts.enriched import ResolvedExtras
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class InternetCloudsParams(BaseModel):
    """YAML-configurable knobs for the internet.clouds rule."""

    gateway_role: str = "router"
    hypervisor_role: str = "hypervisor"
    internet_facing_extras_key: str = "internet_facing"
    internet_facing_truthy_values: list[str] = Field(default_factory=lambda: ["true", "yes", "1"])


def _truthy(value: str, truthy_values: list[str]) -> bool:
    return value.lower() in {v.lower() for v in truthy_values}


def _is_internet_facing(host: EnrichedHost, cfg: InternetCloudsParams) -> bool:
    val = ResolvedExtras(host.extras).as_str(cfg.internet_facing_extras_key)
    if val is None:
        return False
    return _truthy(val, cfg.internet_facing_truthy_values)


class InternetCloudsRule:
    """Attach Internet cloud nodes + links for every internet-facing host."""

    name: str = "internet.clouds"
    priority: int = 200
    description: str = (
        "Create per-host Internet cloud nodes + links for gateways, "
        "hypervisors, and hosts marked internet-facing via extras"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        cfg = InternetCloudsParams()
        for host in hosts:
            role = host.role.value if host.role else None
            if role in (cfg.gateway_role, cfg.hypervisor_role):
                return True
            if _is_internet_facing(host, cfg):
                return True
        return False

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        cfg = coerce_params(params, InternetCloudsParams, self.name)

        for host in ctx.hosts:
            role = host.role.value if host.role else None
            is_gateway = role == cfg.gateway_role
            is_hypervisor = role == cfg.hypervisor_role
            is_inet_facing = _is_internet_facing(host, cfg)

            if not (is_gateway or is_hypervisor or is_inet_facing):
                continue

            host_node_id = f"host:{host.raw.host_id}"
            if ctx.get_node(host_node_id) is None:
                continue

            parent = ctx.parent_of(host_node_id)
            if parent is None:
                continue

            cloud_id = f"internet:{host.raw.host_id}"
            cloud = HierarchyNode(
                id=cloud_id,
                label="Internet",
                node_type=NodeType.INTERNET,
                metadata=NodeMetadata(kind="internet_cloud"),
            )
            ctx.add_node(cloud, parent.id)

            label_placement = LabelPlacement.LINK_LINE if is_gateway else LabelPlacement.NODE
            ctx.add_link(
                source_id=host_node_id,
                target_id=cloud_id,
                label_placement=label_placement,
            )
