"""internet.peer_links — connect peer routers' Internet clouds across the global map.

Runs after ``internet.clouds`` (priority 200) so each gateway already has its
own per-host Internet cloud node. For every gateway with declared peers, this
rule adds a link between *its* Internet cloud and the *peer*'s Internet cloud
so peer routers' internet boxes are visually connected on the global map.

These cross-cloud links are pure topology indicators: no per-line metrics, no
labels (``LabelPlacement.NONE``). Bidirectional peering (A→B and B→A) yields a
single deduplicated link, peers absent from the dataset or without a cloud are
skipped silently, and a host listing itself as its own peer never produces a
self-link.

Replaces the peer-cloud branch of the legacy ``builder/graph.py`` (lines 218-245).
"""

from __future__ import annotations

from pydantic import BaseModel

from zabbix_automap.contracts import EnrichedHost
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class InternetPeerLinksParams(BaseModel):
    """YAML-configurable knobs for the internet.peer_links rule."""

    gateway_role: str = "router"


class InternetPeerLinksRule:
    """Cross-link peer gateways' per-host Internet cloud nodes."""

    name: str = "internet.peer_links"
    priority: int = 210
    description: str = (
        "Connect peer routers' Internet cloud nodes across the global map via cross-cloud links"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        cfg = InternetPeerLinksParams()
        return any(
            h.role is not None and h.role.value == cfg.gateway_role and bool(h.peers) for h in hosts
        )

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        cfg = coerce_params(params, InternetPeerLinksParams, self.name)

        by_name: dict[str, EnrichedHost] = {h.raw.technical_name: h for h in ctx.hosts}
        seen_pairs: set[frozenset[str]] = set()

        for host in ctx.hosts:
            if host.role is None or host.role.value != cfg.gateway_role:
                continue
            if not host.peers:
                continue

            self_cloud_id = f"internet:{host.raw.host_id}"
            if ctx.get_node(self_cloud_id) is None:
                continue

            for peer_rf in host.peers:
                peer_name = peer_rf.value
                if peer_name == host.raw.technical_name:
                    continue
                peer = by_name.get(peer_name)
                if peer is None:
                    continue
                peer_cloud_id = f"internet:{peer.raw.host_id}"
                if ctx.get_node(peer_cloud_id) is None:
                    continue

                pair: frozenset[str] = frozenset({self_cloud_id, peer_cloud_id})
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)

                ctx.add_link(
                    source_id=self_cloud_id,
                    target_id=peer_cloud_id,
                )
