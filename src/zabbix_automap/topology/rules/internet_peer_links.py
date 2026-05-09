"""internet.peer_links — connect peer routers' Internet clouds across the global map.

Runs after ``internet.clouds`` (priority 200) so each city already has a shared
``:wan`` Internet cloud node. For every gateway with declared peers, this rule
adds a link between *its* city's ``:wan`` cloud and the *peer city's* ``:wan``
cloud so peer routers' internet boxes are visually connected on the global map.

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


def _wan_cloud_id(host: EnrichedHost) -> str | None:
    """Return the city-level ``:wan`` cloud id for ``host``, or None if city unknown."""
    if host.city is None:
        return None
    return f"internet:{host.city.value}:wan"


class InternetPeerLinksRule:
    """Cross-link peer gateways' city-level :wan Internet cloud nodes."""

    name: str = "internet.peer_links"
    priority: int = 210
    description: str = (
        "Connect peer routers' city-level :wan Internet cloud nodes across the global map"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        """Return True if any host matches this rule's predicate."""
        cfg = InternetPeerLinksParams()
        return any(
            h.role is not None and h.role.value == cfg.gateway_role and bool(h.peers.value)
            for h in hosts
        )

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        """Add a deduplicated link between each peer router pair's city-level :wan clouds."""
        cfg = coerce_params(params, InternetPeerLinksParams, self.name)

        by_name: dict[str, EnrichedHost] = {h.raw.technical_name: h for h in ctx.hosts}
        seen_pairs: set[frozenset[str]] = set()

        for host in ctx.hosts:
            if host.role is None or host.role.value != cfg.gateway_role:
                continue
            if not host.peers.value:
                continue

            self_cloud_id = _wan_cloud_id(host)
            if self_cloud_id is None or ctx.get_node(self_cloud_id) is None:
                continue

            for peer_name in host.peers.value:
                if peer_name == host.raw.technical_name:
                    continue
                peer = by_name.get(peer_name)
                if peer is None:
                    continue
                peer_cloud_id = _wan_cloud_id(peer)
                if peer_cloud_id is None or ctx.get_node(peer_cloud_id) is None:
                    continue

                pair: frozenset[str] = frozenset({self_cloud_id, peer_cloud_id})
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)

                ctx.add_link(
                    source_id=self_cloud_id,
                    target_id=peer_cloud_id,
                )
