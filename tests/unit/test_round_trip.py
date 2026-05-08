"""Round-trip parity tests: generator -> builder must reproduce the primitive's shape.

These tests catch drift between the factory's host-creation conventions
(``automap.primitive`` tags, inventory shape, macros) and the builder rules
that consume them. They run without Docker by using a recording host writer:
each ``create_host`` call captured by the writer is converted to
:class:`RawHostFacts` (mimicking what ``ZabbixMonitoringSource.fetch_hosts``
would later return) and fed through the full enrichment + topology pipeline.

The pipeline mirrors the production wiring in ``config.local.yaml`` so that
any divergence between the generator side and the builder side surfaces here
rather than at runtime against a live Zabbix.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from zabbix_automap.config.topology_spec import CitySpec, ClientSpec, TopologySpec
from zabbix_automap.contracts import (
    HierarchyNode,
    HostInterface,
    HypervisorClusterPrimitive,
    NodeType,
    RawHostFacts,
    RouterPrimitive,
    ServerGroupPrimitive,
    TopologyTree,
)
from zabbix_automap.enrichment.pipeline import EnrichmentPipeline
from zabbix_automap.enrichment.resolver import FieldResolver
from zabbix_automap.enrichment.sources.host_group import HostGroupConfig, HostGroupSource
from zabbix_automap.enrichment.sources.inventory_field import (
    InventoryFieldConfig,
    InventoryFieldSource,
)
from zabbix_automap.enrichment.sources.macro import MacroConfig, MacroSource
from zabbix_automap.enrichment.sources.tag_namespace import (
    TagNamespaceConfig,
    TagNamespaceSource,
)
from zabbix_automap.generator.orchestrator import TopologyGenerator
from zabbix_automap.topology.engine import RuleEntry, TopologyEngine
from zabbix_automap.topology.rules import RULES

# --------------------------------------------------------------------------- #
# Recording writer + helpers                                                  #
# --------------------------------------------------------------------------- #


@dataclass
class _RecordingHostWriter:
    """``MonitoringHostWriter`` that captures every ``create_host`` call.

    Each captured record stores the full kwargs plus the synthesised
    ``host_id`` so :func:`_hosts_to_facts` can replay them as
    :class:`RawHostFacts`.
    """

    _next_id: int = 0
    hosts: list[dict[str, Any]] = field(default_factory=list)

    def ensure_group(self, name: str) -> str:
        return f"group:{name}"

    def create_host(
        self,
        *,
        hostname: str,
        visible_name: str,
        group_ids: list[str],
        inventory: dict[str, str],
        macros: dict[str, str],
        tag_prefix: str,
        ip: str,
        template_ids: list[str],
        tags: dict[str, list[str]] | None = None,
    ) -> str:
        self._next_id += 1
        host_id = str(self._next_id)
        self.hosts.append(
            {
                "host_id": host_id,
                "hostname": hostname,
                "visible_name": visible_name,
                "group_ids": group_ids,
                "inventory": inventory,
                "macros": macros,
                "tag_prefix": tag_prefix,
                "ip": ip,
                "template_ids": template_ids,
                "tags": tags or {},
            }
        )
        return host_id


def _hosts_to_facts(records: list[dict[str, Any]]) -> list[RawHostFacts]:
    """Convert recorded ``create_host`` kwargs to :class:`RawHostFacts`.

    Mimics what ``ZabbixMonitoringSource.fetch_hosts`` would return for the
    same hosts after they have been written to Zabbix.
    """
    facts: list[RawHostFacts] = []
    for record in records:
        ip: str = record["ip"]
        groups = [g.removeprefix("group:") for g in record["group_ids"]]
        facts.append(
            RawHostFacts(
                source="recorded",
                host_id=record["host_id"],
                technical_name=record["hostname"],
                display_name=record["visible_name"],
                interfaces=[HostInterface(name="agent", ip=ip, is_main=True)],
                inventory=dict(record["inventory"]),
                tags=dict(record["tags"]),
                macros=dict(record["macros"]),
                groups=groups,
                items=[],
            )
        )
    return facts


def _build_enrichment_pipeline() -> EnrichmentPipeline:
    """Mirror the production wiring used by ``config.local.yaml``.

    ``role`` falls back from ``inventory.type`` (set by every factory) to
    Zabbix host group membership ("Routers" -> router etc.). ``clients`` reads
    the multi-valued ``client`` tag stamped by every factory when scoped to a
    client.
    """
    return EnrichmentPipeline(
        location_resolver=FieldResolver(
            sources=[InventoryFieldSource(InventoryFieldConfig(field="location"))],
        ),
        city_resolver=FieldResolver(
            sources=[InventoryFieldSource(InventoryFieldConfig(field="site_city"))],
        ),
        role_resolver=FieldResolver(
            sources=[
                InventoryFieldSource(InventoryFieldConfig(field="type")),
                HostGroupSource(
                    HostGroupConfig(
                        map={
                            "Routers": "router",
                            "Hypervisors": "hypervisor",
                            "Servers": "server",
                        }
                    )
                ),
            ],
        ),
        segment_resolver=None,
        clients_resolver=FieldResolver(
            sources=[TagNamespaceSource(TagNamespaceConfig(tag="client"))],
            multi=True,
        ),
        networks_resolver=FieldResolver(
            sources=[
                InventoryFieldSource(InventoryFieldConfig(field="host_networks", format="csv")),
            ],
        ),
        peers_resolver=FieldResolver(
            sources=[
                MacroSource(MacroConfig(macro="{$AUTOMAP_PEER}")),
                MacroSource(MacroConfig(macro="{$AUTOMAP_PEER_2}")),
                MacroSource(MacroConfig(macro="{$AUTOMAP_PEER_3}")),
                MacroSource(MacroConfig(macro="{$AUTOMAP_PEER_4}")),
                MacroSource(MacroConfig(macro="{$AUTOMAP_PEER_5}")),
            ],
            multi=True,
        ),
    )


def _build_topology_engine() -> TopologyEngine:
    """All eight Phase-4 rules with default params."""
    return TopologyEngine(
        rules=[RuleEntry(rule=spec.rule_cls(), params=spec.params_cls()) for spec in RULES.values()]
    )


def _walk_tree(node: HierarchyNode) -> Iterator[HierarchyNode]:
    """Yield every node in the subtree rooted at ``node`` (DFS)."""
    yield node
    for child in node.children:
        yield from _walk_tree(child)


def _round_trip(spec: TopologySpec) -> TopologyTree:
    """Run ``spec`` through generator -> enrichment -> topology and return the tree."""
    writer = _RecordingHostWriter()
    generator = TopologyGenerator(writer=writer, tag_prefix="test-")
    generator.generate(spec)
    raws = _hosts_to_facts(writer.hosts)
    enriched = _build_enrichment_pipeline().enrich(raws)
    return _build_topology_engine().build(enriched).tree


# --------------------------------------------------------------------------- #
# Round-trip test cases                                                       #
# --------------------------------------------------------------------------- #


class TestRouterRoundTrip:
    def test_single_router_yields_one_gateway(self) -> None:
        spec = TopologySpec(
            clients=[
                ClientSpec(
                    name="t",
                    cities=[
                        CitySpec(
                            location="Russia",
                            city="Moscow",
                            blocks=[RouterPrimitive()],
                        ),
                    ],
                )
            ]
        )
        tree = _round_trip(spec)
        gateways = [n for n in _walk_tree(tree.root) if n.node_type == NodeType.GATEWAY]
        assert len(gateways) == 1
        assert "router-mos-00" in gateways[0].label

    def test_router_creates_internet_cloud(self) -> None:
        """``internet.clouds`` should attach a per-host Internet node to the router."""
        spec = TopologySpec(
            clients=[
                ClientSpec(
                    name="t",
                    cities=[
                        CitySpec(
                            location="Russia",
                            city="Moscow",
                            blocks=[RouterPrimitive()],
                        ),
                    ],
                )
            ]
        )
        tree = _round_trip(spec)
        clouds = [n for n in _walk_tree(tree.root) if n.node_type == NodeType.INTERNET]
        assert len(clouds) == 1


class TestServerGroupRoundTrip:
    def test_creates_n_hosts(self) -> None:
        spec = TopologySpec(
            clients=[
                ClientSpec(
                    name="t",
                    cities=[
                        CitySpec(
                            location="Russia",
                            city="Moscow",
                            blocks=[ServerGroupPrimitive(count=5)],
                        ),
                    ],
                )
            ]
        )
        tree = _round_trip(spec)
        hosts = [n for n in _walk_tree(tree.root) if n.node_type == NodeType.HOST]
        assert len(hosts) == 5

    def test_public_servers_attach_to_edge_cloud(self) -> None:
        """addressing=public (default) → servers link to internet:<city>:edge.

        The factory sets ``inventory["type"] = primitive.role`` which the
        enrichment pipeline resolves as the host ``role``.  ``InternetCloudsRule``
        requires ``role == "server"`` (its ``server_role`` param default) before
        it checks the ``automap.addressing`` tag, so the primitive role must be
        ``"server"`` for the `:edge` link to be created.
        """
        spec = TopologySpec(
            clients=[
                ClientSpec(
                    name="t",
                    cities=[
                        CitySpec(
                            location="Russia",
                            city="Moscow",
                            blocks=[
                                ServerGroupPrimitive(count=3, role="server", addressing="public"),
                            ],
                        ),
                    ],
                )
            ]
        )
        tree = _round_trip(spec)
        edge_links = [link for link in tree.links if link.target_id == "internet:Moscow:edge"]
        assert len(edge_links) == 3

    def test_private_servers_do_not_attach_to_edge_cloud(self) -> None:
        """addressing=private → no link to :edge cloud."""
        spec = TopologySpec(
            clients=[
                ClientSpec(
                    name="t",
                    cities=[
                        CitySpec(
                            location="Russia",
                            city="Moscow",
                            blocks=[
                                ServerGroupPrimitive(count=2, role="rack", addressing="private"),
                            ],
                        ),
                    ],
                )
            ]
        )
        tree = _round_trip(spec)
        edge_links = [link for link in tree.links if link.target_id == "internet:Moscow:edge"]
        assert edge_links == []

    def test_public_with_vpn_localnet_creates_dashed_links(self) -> None:
        """vpn_localnet=<subnet> → dashed VPN link per server to the localnet cloud.

        The hypervisor cluster (mode=small, vms_per_subnet=2) creates VMs on
        subnet ``10.0.0.0/24`` (via ``_subnet_for(0)``). ``LocalnetPlacementRule``
        materialises a LOCALNET cloud with ``extra["subnet"] == "10.0.0.0/24"``
        inside that subnet container.  Pointing ``vpn_localnet`` at the same CIDR
        ensures ``VpnLocalnetLinksRule`` resolves the target and stamps
        ``"vpn_localnet_links"`` on each resulting link.
        """
        spec = TopologySpec(
            clients=[
                ClientSpec(
                    name="t",
                    cities=[
                        CitySpec(
                            location="Russia",
                            city="Moscow",
                            blocks=[
                                RouterPrimitive(),
                                HypervisorClusterPrimitive(mode="small", vms_per_subnet=2),
                                ServerGroupPrimitive(
                                    count=2,
                                    role="app",
                                    addressing="public",
                                    vpn_localnet="10.0.0.0/24",
                                ),
                            ],
                        ),
                    ],
                )
            ]
        )
        tree = _round_trip(spec)
        vpn_links = [link for link in tree.links if "vpn_localnet_links" in link.applied_rules]
        assert len(vpn_links) == 2


class TestHypervisorClusterRoundTrip:
    def test_small_mode_yields_one_hyp_plus_n_vms(self) -> None:
        """small mode = 1 hypervisor + ``vms_per_subnet`` VMs, all NodeType.HOST."""
        spec = TopologySpec(
            clients=[
                ClientSpec(
                    name="t",
                    cities=[
                        CitySpec(
                            location="Russia",
                            city="Moscow",
                            blocks=[
                                HypervisorClusterPrimitive(mode="small", vms_per_subnet=3),
                            ],
                        ),
                    ],
                )
            ]
        )
        tree = _round_trip(spec)
        hosts = [n for n in _walk_tree(tree.root) if n.node_type == NodeType.HOST]
        assert len(hosts) == 4  # 1 hyp + 3 VMs

    def test_large_mode_yields_two_hyps(self) -> None:
        """large mode = 2 hypervisors with VMs split across them."""
        spec = TopologySpec(
            clients=[
                ClientSpec(
                    name="t",
                    cities=[
                        CitySpec(
                            location="Russia",
                            city="Moscow",
                            blocks=[
                                HypervisorClusterPrimitive(mode="large", vms_per_subnet=4),
                            ],
                        ),
                    ],
                )
            ]
        )
        tree = _round_trip(spec)
        hosts = [n for n in _walk_tree(tree.root) if n.node_type == NodeType.HOST]
        assert len(hosts) == 6  # 2 hyps + 4 VMs

    def test_shared_mode_creates_vms_across_subnets(self) -> None:
        """shared mode = 1 hypervisor + (vms_per_subnet * subnet_count) VMs."""
        spec = TopologySpec(
            clients=[
                ClientSpec(
                    name="t",
                    cities=[
                        CitySpec(
                            location="Russia",
                            city="Moscow",
                            blocks=[
                                HypervisorClusterPrimitive(
                                    mode="shared",
                                    vms_per_subnet=2,
                                    subnet_count=3,
                                ),
                            ],
                        ),
                    ],
                )
            ]
        )
        tree = _round_trip(spec)
        hosts = [n for n in _walk_tree(tree.root) if n.node_type == NodeType.HOST]
        assert len(hosts) == 7  # 1 hyp + (2 * 3) VMs

    def test_subnet_subblocks_created_for_vms(self) -> None:
        """``hypervisor.subnet_subblocks`` should create a CIDR-labelled container."""
        spec = TopologySpec(
            clients=[
                ClientSpec(
                    name="t",
                    cities=[
                        CitySpec(
                            location="Russia",
                            city="Moscow",
                            blocks=[
                                HypervisorClusterPrimitive(mode="small", vms_per_subnet=3),
                            ],
                        ),
                    ],
                )
            ]
        )
        tree = _round_trip(spec)
        subnet_containers = [
            n
            for n in _walk_tree(tree.root)
            if n.node_type == NodeType.CONTAINER and "/" in n.label and "10.0.0.0/" in n.label
        ]
        assert len(subnet_containers) >= 1


class TestMultiPrimitiveRoundTrip:
    def test_router_plus_hypervisor_cluster(self) -> None:
        """Router serving the cluster's subnet should be moved into the subnet block.

        With ``router.inner_placement`` engaged, the gateway count is unchanged
        (1) and host count reflects 1 hyp + 3 VMs (the router stays a GATEWAY,
        not a HOST).
        """
        spec = TopologySpec(
            clients=[
                ClientSpec(
                    name="t",
                    cities=[
                        CitySpec(
                            location="Russia",
                            city="Moscow",
                            blocks=[
                                RouterPrimitive(networks=["10.0.0.0/24"]),
                                HypervisorClusterPrimitive(mode="small", vms_per_subnet=3),
                            ],
                        ),
                    ],
                )
            ]
        )
        tree = _round_trip(spec)
        gateways = [n for n in _walk_tree(tree.root) if n.node_type == NodeType.GATEWAY]
        hosts = [n for n in _walk_tree(tree.root) if n.node_type == NodeType.HOST]
        assert len(gateways) == 1
        assert len(hosts) == 4  # 1 hyp + 3 VMs

    def test_two_cities_with_peering(self) -> None:
        """Two routers peering yields exactly one cross-cloud Internet link."""
        spec = TopologySpec(
            clients=[
                ClientSpec(
                    name="t",
                    cities=[
                        CitySpec(
                            location="Russia",
                            city="Moscow",
                            blocks=[RouterPrimitive(peer_cities=["Frankfurt"])],
                        ),
                        CitySpec(
                            location="Germany",
                            city="Frankfurt",
                            blocks=[RouterPrimitive(peer_cities=["Moscow"])],
                        ),
                    ],
                )
            ]
        )
        tree = _round_trip(spec)
        cross_cloud_links = [
            link
            for link in tree.links
            if link.source_id.startswith("internet:") and link.target_id.startswith("internet:")
        ]
        assert len(cross_cloud_links) == 1


class TestProvenanceFlowsThrough:
    def test_provenance_recorded_in_round_trip(self) -> None:
        """Rules executed in the round trip stamp ``applied_rules`` on touched nodes."""
        spec = TopologySpec(
            clients=[
                ClientSpec(
                    name="t",
                    cities=[
                        CitySpec(
                            location="Russia",
                            city="Moscow",
                            blocks=[
                                HypervisorClusterPrimitive(mode="small", vms_per_subnet=2),
                            ],
                        ),
                    ],
                )
            ]
        )
        tree = _round_trip(spec)
        nodes_with_rules = [n for n in _walk_tree(tree.root) if n.metadata.applied_rules]
        assert nodes_with_rules
        rule_names: set[str] = set()
        for node in nodes_with_rules:
            rule_names.update(node.metadata.applied_rules)
        assert "initial_placement" in rule_names
