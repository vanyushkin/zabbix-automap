"""vpn_localnet_links — dashed link from server to its localnet target.

Reads ``automap.vpn_localnet=<segment>`` tag on each server. Resolves the
target by preferring an existing ``localnet`` cloud whose
``metadata.extra['subnet']`` equals the segment; falls back to a GATEWAY
node whose label or extras carry the segment marker; otherwise skips
silently.
"""

from __future__ import annotations

from pydantic import BaseModel

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    ItemRef,
    LabelPlacement,
    NodeType,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class VpnLocalnetLinksParams(BaseModel):
    """YAML-configurable knobs."""

    primitive_tag_key: str = "automap.primitive"
    primitive_tag_value: str = "server"
    vpn_tag_key: str = "automap.vpn_localnet"


def _vpn_segment(host: EnrichedHost, key: str) -> str | None:
    values = host.raw.tags.get(key, [])
    return values[0] if values else None


def _localnet_for_segment(ctx: TopologyContext, segment: str) -> HierarchyNode | None:
    for node in ctx.find_nodes(node_type=NodeType.LOCALNET):
        if node.metadata.extra.get("subnet") == segment:
            return node
    return None


def _router_for_segment(ctx: TopologyContext, segment: str) -> HierarchyNode | None:
    for node in ctx.find_nodes(node_type=NodeType.GATEWAY):
        if segment in node.label or node.metadata.extra.get("subnet") == segment:
            return node
    return None


def _vpn_ip(host: EnrichedHost, tag_key: str = "automap.vpn_ip") -> str:
    values = host.raw.tags.get(tag_key, [])
    return values[0] if values else ""


def _vpn_traffic_refs(host: EnrichedHost) -> tuple[ItemRef, ItemRef] | None:
    """VPN-iface refs (tun0). Fall back to ``host_traffic_items`` (eth0)
    when the VPN-specific items aren't resolved (F-20).

    Rationale: F-20 made ``host_metric_stamping`` skip VPN-tagged hosts so
    the host icon stays clean. If we then leave the VPN link without a
    metric source, the user loses the throughput entirely. The eth0
    fallback is meaningful for VPN endpoints because the VPN traffic flows
    through eth0 anyway — the number is correct, just one layer down.
    """
    for key in ("vpn_traffic_items", "host_traffic_items"):
        field = host.extras.get(key)
        if field is None:
            continue
        value = field.value
        if not isinstance(value, tuple) or len(value) < 2:
            continue
        in_ref, out_ref = value[0], value[1]
        if isinstance(in_ref, ItemRef) and isinstance(out_ref, ItemRef):
            return in_ref, out_ref
    return None


class VpnLocalnetLinksRule:
    """Add a dashed link from each server tagged with automap.vpn_localnet."""

    name: str = "vpn_localnet_links"
    priority: int = 240
    description: str = (
        "Add a dashed link from each server tagged with automap.vpn_localnet "
        "to the matching localnet cloud (or serving router fallback)"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        """Return True if any host matches this rule's predicate."""
        cfg = VpnLocalnetLinksParams()
        return any(_vpn_segment(h, cfg.vpn_tag_key) for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        """Add dashed link from each VPN-tagged server to matching localnet cloud or router."""
        cfg = coerce_params(params, VpnLocalnetLinksParams, self.name)

        for h in ctx.hosts:
            if cfg.primitive_tag_value not in h.raw.tags.get(cfg.primitive_tag_key, []):
                continue
            segment = _vpn_segment(h, cfg.vpn_tag_key)
            if segment is None:
                continue
            target = _localnet_for_segment(ctx, segment) or _router_for_segment(ctx, segment)
            if target is None:
                continue
            host_node_id = f"host:{h.raw.host_id}"
            if ctx.get_node(host_node_id) is None:
                continue
            label_override = _vpn_ip(h)
            refs = _vpn_traffic_refs(h)
            in_metric, out_metric = (refs[0], refs[1]) if refs else (None, None)
            ctx.add_link(
                source_id=host_node_id,
                target_id=target.id,
                label_placement=LabelPlacement.LINK_LINE,
                label_override=label_override,
                in_metric=in_metric,
                out_metric=out_metric,
            )
