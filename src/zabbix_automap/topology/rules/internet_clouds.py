"""internet.clouds — per-city consolidated Internet clouds.

Replaces per-host ``internet:<host_id>`` clouds with at most two shared
nodes per city:

- ``internet:<city>:wan``  — terminus for every router in the city; carries
  the bandwidth-labelled link.
- ``internet:<city>:edge`` — terminus for every internet-facing non-router
  host (hypervisors, internet-facing VMs by extras flag, ``addressing=public``
  servers); placed at the city's left edge via ``geometry_hint='left-edge'``.

The two clouds are independent terminals — there is no inter-cloud link.
"""

from __future__ import annotations

from collections.abc import Iterable

from pydantic import BaseModel, Field

from zabbix_automap.contracts import (
    EnrichedHost,
    GeometryHint,
    HierarchyNode,
    LabelPlacement,
    NodeMetadata,
    NodeType,
)
from zabbix_automap.contracts.enriched import ResolvedExtras
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class InternetCloudsParams(BaseModel):
    """YAML-configurable knobs for internet.clouds."""

    gateway_role: str = "router"
    hypervisor_role: str = "hypervisor"
    server_role: str = "server"
    vm_role: str = "vm"
    internet_facing_extras_key: str = "internet_facing"
    internet_facing_truthy_values: list[str] = Field(default_factory=lambda: ["true", "yes", "1"])
    public_addressing_value: str = "public"


def _truthy(value: str, truthy_values: list[str]) -> bool:
    return value.lower() in {v.lower() for v in truthy_values}


def _is_internet_facing_extras(host: EnrichedHost, cfg: InternetCloudsParams) -> bool:
    val = ResolvedExtras(host.extras).as_str(cfg.internet_facing_extras_key)
    return val is not None and _truthy(val, cfg.internet_facing_truthy_values)


def _is_public_server(host: EnrichedHost, cfg: InternetCloudsParams) -> bool:
    if host.role is None or host.role.value != cfg.server_role:
        return False
    addressing = host.raw.tags.get("automap.addressing", [])
    return cfg.public_addressing_value in addressing


def _is_edge_host(host: EnrichedHost, cfg: InternetCloudsParams) -> bool:
    role = host.role.value if host.role else None
    if role == cfg.hypervisor_role:
        return True
    if role == cfg.vm_role and _is_internet_facing_extras(host, cfg):
        return True
    return _is_public_server(host, cfg)


def _is_router(host: EnrichedHost, cfg: InternetCloudsParams) -> bool:
    return host.role is not None and host.role.value == cfg.gateway_role


def _hosts_by_city(hosts: Iterable[EnrichedHost]) -> dict[str, list[EnrichedHost]]:
    out: dict[str, list[EnrichedHost]] = {}
    for h in hosts:
        if h.city is None:
            continue
        out.setdefault(h.city.value, []).append(h)
    return out


def _find_city_container_id(ctx: TopologyContext, city_hosts: list[EnrichedHost]) -> str | None:
    for h in city_hosts:
        host_node_id = f"host:{h.raw.host_id}"
        if ctx.get_node(host_node_id) is None:
            continue
        cur = ctx.parent_of(host_node_id)
        while cur is not None:
            if cur.metadata.kind == "city":
                return cur.id
            cur = ctx.parent_of(cur.id)
    return None


def _ensure_cloud(
    ctx: TopologyContext,
    *,
    cloud_id: str,
    parent_id: str,
    geometry_hint: GeometryHint | None = None,
) -> None:
    if ctx.get_node(cloud_id) is not None:
        return
    ctx.add_node(
        HierarchyNode(
            id=cloud_id,
            label="Internet",
            node_type=NodeType.INTERNET,
            metadata=NodeMetadata(kind="internet_cloud", geometry_hint=geometry_hint),
        ),
        parent_id,
    )


class InternetCloudsRule:
    """Per-city consolidated Internet clouds (max 2 — `:wan` and `:edge`)."""

    name: str = "internet.clouds"
    priority: int = 200
    description: str = (
        "Per-city consolidated Internet clouds: :wan for routers (link-line "
        "labelled), :edge for non-router internet-facing hosts (left-anchored)."
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        """Return True if any host matches this rule's predicate."""
        cfg = InternetCloudsParams()
        return any(_is_router(h, cfg) or _is_edge_host(h, cfg) for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        """Materialise per-city :wan and :edge Internet clouds; link routers/edge hosts to them."""
        cfg = coerce_params(params, InternetCloudsParams, self.name)

        for city, city_hosts in _hosts_by_city(ctx.hosts).items():
            self._process_city(ctx, cfg, city, city_hosts)

    def _process_city(
        self,
        ctx: TopologyContext,
        cfg: InternetCloudsParams,
        city: str,
        city_hosts: list[EnrichedHost],
    ) -> None:
        routers = [h for h in city_hosts if _is_router(h, cfg)]
        edges = [h for h in city_hosts if _is_edge_host(h, cfg)]
        if not routers and not edges:
            return

        city_container_id = _find_city_container_id(ctx, city_hosts)
        if city_container_id is None:
            return

        if routers:
            wan_id = f"internet:{city}:wan"
            _ensure_cloud(
                ctx,
                cloud_id=wan_id,
                parent_id=city_container_id,
                geometry_hint="right-edge",
            )
            for r in routers:
                self._add_link(ctx, r, wan_id, LabelPlacement.LINK_LINE)

        if edges:
            edge_id = f"internet:{city}:edge"
            _ensure_cloud(
                ctx,
                cloud_id=edge_id,
                parent_id=city_container_id,
                geometry_hint="left-edge",
            )
            for e in edges:
                self._add_link(ctx, e, edge_id, LabelPlacement.NODE)

    @staticmethod
    def _add_link(
        ctx: TopologyContext,
        host: EnrichedHost,
        target_id: str,
        placement: LabelPlacement,
    ) -> None:
        host_node_id = f"host:{host.raw.host_id}"
        if ctx.get_node(host_node_id) is None:
            return
        ctx.add_link(
            source_id=host_node_id,
            target_id=target_id,
            label_placement=placement,
        )
