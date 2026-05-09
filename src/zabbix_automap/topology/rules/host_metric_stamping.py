"""host_metric_stamping — move metric labels off NODE-placement links.

Walks every link with ``label_placement=LabelPlacement.NODE``, looks up
``ItemRef`` pairs prefetched into ``EnrichedHost.extras['host_traffic_items']``
by ``Pipeline._prefetch_host_traffic_items``, and stamps them onto the
**source** ``HierarchyNode.metadata.host_metrics``. The link itself is
muted (``label_placement = LabelPlacement.NONE``) so the renderer doesn't
paint it.
"""

from __future__ import annotations

from collections.abc import Iterator

from pydantic import BaseModel

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    ItemRef,
    LabelPlacement,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class HostMetricStampingParams(BaseModel):
    """YAML-configurable knobs."""

    extras_key: str = "host_traffic_items"
    # F-20: hosts whose traffic is already represented on a VPN link should
    # NOT have the same metric duplicated onto the host icon. When this tag
    # is present on the host, host_metric_stamping skips the host so the
    # VPN link is the single source of truth for that host's throughput.
    skip_when_tag_present: str = "automap.vpn_localnet"


def _refs_pair(host: EnrichedHost, extras_key: str) -> tuple[ItemRef, ItemRef] | None:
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


def _walk(node: HierarchyNode) -> Iterator[HierarchyNode]:
    yield node
    for child in node.children:
        yield from _walk(child)


class HostMetricStampingRule:
    """Lift NODE-placement link metrics onto the source host node."""

    name: str = "host_metric_stamping"
    priority: int = 260
    description: str = (
        "Move metric labels from NODE-placement links onto the source host node "
        "and silence the link line"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        """Return True if any host matches this rule's predicate."""
        cfg = HostMetricStampingParams()
        return any(cfg.extras_key in h.extras for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        """Move host_traffic_items refs off NODE-placement links onto source nodes; mute link."""
        cfg = coerce_params(params, HostMetricStampingParams, self.name)

        host_by_id: dict[str, EnrichedHost] = {f"host:{h.raw.host_id}": h for h in ctx.hosts}
        node_index: dict[str, HierarchyNode] = {n.id: n for n in _walk(ctx.tree.root)}

        for link in ctx.tree.links:
            if link.label_placement is not LabelPlacement.NODE:
                continue
            host = host_by_id.get(link.source_id)
            if host is None:
                continue
            # F-20: VPN-tagged hosts have their throughput represented on the
            # ``vpn_localnet_links``-created VPN link. Stamping host_traffic_items
            # onto the same host's icon would duplicate the speed (host icon +
            # VPN waypoint), and visually crowd dedicated_server clusters where
            # adjacent host icons end up with overlapping metric labels. Skip
            # the host here so the VPN link is the only place the speed shows.
            if cfg.skip_when_tag_present and cfg.skip_when_tag_present in host.raw.tags:
                continue
            pair = _refs_pair(host, cfg.extras_key)
            if pair is None:
                continue
            source_node = node_index.get(link.source_id)
            if source_node is None:
                continue
            in_ref, out_ref = pair
            source_node.metadata.host_metrics["in"] = in_ref
            source_node.metadata.host_metrics["out"] = out_ref
            if self.name not in source_node.metadata.applied_rules:
                source_node.metadata.applied_rules.append(self.name)
            link.label_placement = LabelPlacement.NONE
            if self.name not in link.applied_rules:
                link.applied_rules.append(self.name)
