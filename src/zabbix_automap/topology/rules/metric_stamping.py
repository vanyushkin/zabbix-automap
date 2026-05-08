"""metric_stamping — fill in_metric/out_metric on router uplink/downlink links.

Pure consumer of ``EnrichedHost.extras['wan_items']`` and
``extras['router_lan_items']`` populated by
``Pipeline._prefetch_wan_items`` and ``_prefetch_router_lan_items``.
Stamps the matching links without making any network calls.

WAN refs (eth0 / wan_if) go on the single ``router→internet:<city>:wan``
link per router. LAN refs (eth1 / lan_if) go on every ``router→localnet:*``
link the router is wired into — including reference-node copies created
by ``router.subnet_references``, since the rendered selement uses the
original host's hostid and the stamped macros resolve correctly there.
"""

from __future__ import annotations

from pydantic import BaseModel

from zabbix_automap.contracts import EnrichedHost, ItemRef, NodeType, TopologyLink
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class MetricStampingParams(BaseModel):
    """YAML-configurable knobs."""

    extras_key: str = "wan_items"
    lan_extras_key: str = "router_lan_items"


def _items_pair(host: EnrichedHost, extras_key: str) -> tuple[ItemRef, ItemRef] | None:
    field = host.extras.get(extras_key)
    if field is None:
        return None
    value = field.value
    if not isinstance(value, tuple) or len(value) < 2:
        return None
    in_ref, out_ref = value[0], value[1]
    if not isinstance(in_ref, ItemRef) or not isinstance(out_ref, ItemRef):
        return None
    return in_ref, out_ref


class MetricStampingRule:
    """Stamp WAN/LAN ItemRef pairs onto router uplink and downlink links."""

    name: str = "metric_stamping"
    priority: int = 250
    description: str = (
        "Stamp WAN refs from extras['wan_items'] onto router→internet:<city>:wan, "
        "and LAN refs from extras['router_lan_items'] onto every router→localnet:* link"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        cfg = MetricStampingParams()
        return any(cfg.extras_key in h.extras or cfg.lan_extras_key in h.extras for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        cfg = coerce_params(params, MetricStampingParams, self.name)

        localnet_ids = {n.id for n in ctx.find_nodes(node_type=NodeType.LOCALNET)}

        for h in ctx.hosts:
            if h.role is None or h.role.value != "router":
                continue
            host_id = h.raw.host_id
            host_node_id = f"host:{host_id}"

            # WAN side — single link to the city's :wan cloud.
            wan_pair = _items_pair(h, cfg.extras_key)
            if wan_pair is not None and h.city is not None:
                wan_id = f"internet:{h.city.value}:wan"
                link = ctx.find_link(host_node_id, wan_id)
                if link is not None:
                    self._stamp(link, wan_pair[0], wan_pair[1])

            # LAN side — every router→localnet:* link (originals + ref copies).
            lan_pair = _items_pair(h, cfg.lan_extras_key)
            if lan_pair is None:
                continue
            for link in ctx.tree.links:
                if link.target_id not in localnet_ids:
                    continue
                if not self._link_belongs_to_router(link, host_id):
                    continue
                self._stamp(link, lan_pair[0], lan_pair[1])

    def _stamp(self, link: TopologyLink, in_ref: ItemRef, out_ref: ItemRef) -> None:
        link.in_metric = in_ref
        link.out_metric = out_ref
        if self.name not in link.applied_rules:
            link.applied_rules.append(self.name)

    @staticmethod
    def _link_belongs_to_router(link: TopologyLink, router_host_id: str) -> bool:
        """A router→localnet link's source is either ``host:<id>`` or
        ``ref:host:<id>@<parent>`` — the latter is created by
        ``router.subnet_references`` and renders with the same hostid in
        Zabbix sysmap, so its labels resolve to the router's items."""
        host_prefix = f"host:{router_host_id}"
        ref_prefix = f"ref:host:{router_host_id}"
        return link.source_id == host_prefix or link.source_id.startswith(f"{ref_prefix}@")
