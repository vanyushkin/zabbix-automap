"""Round-trip parity: generator → MetricsPusher → resolver-expected item keys.

Pins the contract that ``MetricsPusher`` produces the same item keys that the
source resolvers (``wan_items``, ``host_traffic_items``, ``vpn_traffic_items``,
``router_lan_items``) ask for downstream. Without this test, the pusher could
drift from any of those resolvers silently — the existing pusher unit tests
exercise the pusher in isolation, and the topology round-trip
(``test_round_trip.py``) skips the metrics layer entirely.

Boundary mocks: only ``ZabbixAPI`` and ``time.sleep`` are stubbed; the
generator, host writer, enrichment pipeline, and pusher all run their real
code paths.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from unittest.mock import MagicMock, patch

from zabbix_automap.config.topology_spec import CitySpec, ClientSpec, TopologySpec
from zabbix_automap.contracts import (
    HostInterface,
    RawHostFacts,
    RouterPrimitive,
    ServerGroupPrimitive,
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
from zabbix_automap.generator.metrics.pusher import MetricsPusher
from zabbix_automap.generator.orchestrator import TopologyGenerator
from zabbix_automap.sources.host_traffic_items import resolve_host_traffic_item_keys
from zabbix_automap.sources.router_lan_items import resolve_router_lan_item_keys
from zabbix_automap.sources.vpn_traffic_items import resolve_vpn_traffic_item_keys
from zabbix_automap.sources.wan_items import resolve_wan_item_keys


@dataclass
class _RecordingHostWriter:
    """``MonitoringHostWriter`` that captures every ``create_host`` call."""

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
    """Convert recorded ``create_host`` kwargs to :class:`RawHostFacts`."""
    facts: list[RawHostFacts] = []
    for record in records:
        groups = [g.removeprefix("group:") for g in record["group_ids"]]
        facts.append(
            RawHostFacts(
                source="recorded",
                host_id=record["host_id"],
                technical_name=record["hostname"],
                display_name=record["visible_name"],
                interfaces=[HostInterface(name="agent", ip=record["ip"], is_main=True)],
                inventory=dict(record["inventory"]),
                tags=dict(record["tags"]),
                macros=dict(record["macros"]),
                groups=groups,
                items=[],
            )
        )
    return facts


def _hosts_to_pusher_payload(
    records: list[dict[str, Any]], tag_prefix: str
) -> list[dict[str, Any]]:
    """Shape ``records`` like ``ZabbixAPI.host.get(tags=[...], selectInventory, selectTags)``.

    Every recorded host is tagged with ``automap.primitive=...`` by the
    factories; production also stamps ``<tag_prefix>=true`` to mark generated
    hosts. The pusher filters on the tag_prefix tag, so we add it here.
    """
    out: list[dict[str, Any]] = []
    for r in records:
        tags = [{"tag": k, "value": v} for k, vs in r["tags"].items() for v in vs]
        tags.append({"tag": tag_prefix, "value": "true"})
        out.append(
            {
                "hostid": r["host_id"],
                "host": r["hostname"],
                "inventory": dict(r["inventory"]),
                "tags": tags,
            }
        )
    return out


def _build_enrichment_pipeline() -> EnrichmentPipeline:
    return EnrichmentPipeline(
        location_resolver=FieldResolver(
            sources=[InventoryFieldSource(InventoryFieldConfig(field="location"))]
        ),
        city_resolver=FieldResolver(
            sources=[InventoryFieldSource(InventoryFieldConfig(field="site_city"))]
        ),
        role_resolver=FieldResolver(
            sources=[
                InventoryFieldSource(InventoryFieldConfig(field="type")),
                HostGroupSource(
                    HostGroupConfig(
                        map={"Routers": "router", "Hypervisors": "hypervisor", "Servers": "server"}
                    )
                ),
            ],
        ),
        segment_resolver=None,
        clients_resolver=FieldResolver(
            sources=[TagNamespaceSource(TagNamespaceConfig(tag="client"))], multi=True
        ),
        networks_resolver=FieldResolver(
            sources=[
                InventoryFieldSource(InventoryFieldConfig(field="host_networks", format="csv"))
            ]
        ),
        peers_resolver=FieldResolver(
            sources=[MacroSource(MacroConfig(macro="{$AUTOMAP_PEER}"))], multi=True
        ),
    )


def _make_zapi(
    hosts_payload: list[dict[str, Any]], created_items: list[dict[str, Any]]
) -> MagicMock:
    """Wire a MagicMock ``ZabbixAPI`` to look like an empty-state Zabbix.

    ``host.get`` returns the supplied hosts; ``item.get`` returns no existing
    items (forces create); ``item.create`` appends to ``created_items`` so the
    test can inspect the keys.
    """
    zapi = MagicMock()
    zapi.host.get.return_value = hosts_payload
    zapi.item.get.return_value = []

    def _capture_create(items: list[dict[str, Any]]) -> dict[str, Any]:
        created_items.extend(items)
        return {"itemids": [str(i) for i in range(len(items))]}

    zapi.item.create.side_effect = _capture_create
    zapi.history.push.return_value = {"response": "success"}
    return zapi


def _push_and_collect_keys(
    spec: TopologySpec, tag_prefix: str = "automap-test"
) -> tuple[list[dict[str, Any]], dict[str, set[str]]]:
    """Run generator → pusher and return (records, keys_per_hostid).

    ``keys_per_hostid`` maps each host's id to the set of item keys the pusher
    created for it.
    """
    writer = _RecordingHostWriter()
    TopologyGenerator(writer=writer, tag_prefix=tag_prefix).generate(spec)

    created: list[dict[str, Any]] = []
    zapi = _make_zapi(_hosts_to_pusher_payload(writer.hosts, tag_prefix), created)
    with patch("zabbix_automap.generator.metrics.pusher.time.sleep"):
        MetricsPusher(zapi, seed=0, tag_prefix=tag_prefix).push_snapshot()

    keys_per_host: dict[str, set[str]] = {}
    for item in created:
        keys_per_host.setdefault(item["hostid"], set()).add(item["key_"])
    return writer.hosts, keys_per_host


def test_linux_router_pusher_keys_cover_wan_resolver_keys() -> None:
    """For a linux router (default OS), the pusher creates the eth0
    in/out items that ``wan_items.resolve_wan_item_keys`` will request later.
    """
    spec = TopologySpec(
        shared=[
            CitySpec(
                location="Russia",
                city="Moscow",
                blocks=[RouterPrimitive(os_type="linux")],
            )
        ]
    )
    records, keys_per_host = _push_and_collect_keys(spec)
    raws = _hosts_to_facts(records)
    enriched = _build_enrichment_pipeline().enrich(raws)
    router = next(h for h in enriched if h.raw.tags.get("automap.primitive") == ["router"])

    in_key, out_key = resolve_wan_item_keys(router)
    pusher_keys = keys_per_host[router.raw.host_id]
    assert in_key in pusher_keys, (in_key, pusher_keys)
    assert out_key in pusher_keys, (out_key, pusher_keys)


def test_snmp_router_pusher_keys_cover_wan_resolver_keys() -> None:
    """A SNMP router (MikroTik) gets ``ether1`` items per the SNMP schema,
    matching the resolver's SNMP default."""
    spec = TopologySpec(
        shared=[
            CitySpec(
                location="Russia",
                city="Moscow",
                blocks=[RouterPrimitive(os_type="snmp")],
            )
        ]
    )
    records, keys_per_host = _push_and_collect_keys(spec)
    raws = _hosts_to_facts(records)
    enriched = _build_enrichment_pipeline().enrich(raws)
    router = next(h for h in enriched if h.raw.tags.get("automap.primitive") == ["router"])

    in_key, out_key = resolve_wan_item_keys(router)
    pusher_keys = keys_per_host[router.raw.host_id]
    assert "ether1" in in_key
    assert in_key in pusher_keys, (in_key, pusher_keys)
    assert out_key in pusher_keys, (out_key, pusher_keys)


def test_linux_router_pusher_keys_cover_lan_resolver_keys() -> None:
    """LAN-side resolver (``router_lan_items``) reads ``{$AUTOMAP_LAN_IF}``
    and asks for ``net.if.in[ethN]/out[ethN]``; the pusher ships those because
    INTERFACES['linux'] includes both eth0 and eth1."""
    spec = TopologySpec(
        shared=[
            CitySpec(
                location="Russia",
                city="Moscow",
                blocks=[RouterPrimitive(os_type="linux")],
            )
        ]
    )
    records, keys_per_host = _push_and_collect_keys(spec)
    raws = _hosts_to_facts(records)
    enriched = _build_enrichment_pipeline().enrich(raws)
    router = next(h for h in enriched if h.raw.tags.get("automap.primitive") == ["router"])

    lan = resolve_router_lan_item_keys(router)
    assert lan is not None, "linux router must have a LAN item resolution"
    in_key, out_key = lan
    pusher_keys = keys_per_host[router.raw.host_id]
    assert in_key in pusher_keys, (in_key, pusher_keys)
    assert out_key in pusher_keys, (out_key, pusher_keys)


def test_linux_server_pusher_keys_cover_host_traffic_resolver_keys() -> None:
    """Non-router hosts use the host_traffic resolver — eth0 by default for
    linux servers, with the pusher ensuring those items exist."""
    spec = TopologySpec(
        shared=[
            CitySpec(
                location="L",
                city="C",
                blocks=[
                    RouterPrimitive(),  # peer for client subnet rules
                    ServerGroupPrimitive(count=1, role="app", addressing="public"),
                ],
            )
        ]
    )
    records, keys_per_host = _push_and_collect_keys(spec)
    raws = _hosts_to_facts(records)
    enriched = _build_enrichment_pipeline().enrich(raws)
    server = next(h for h in enriched if h.raw.tags.get("automap.primitive") == ["server"])

    in_key, out_key = resolve_host_traffic_item_keys(server)
    pusher_keys = keys_per_host[server.raw.host_id]
    assert in_key in pusher_keys
    assert out_key in pusher_keys


def test_vpn_server_pusher_keys_cover_vpn_resolver_keys() -> None:
    """A VPN-tagged linux server gets ``net.if.in[tun0]/out[tun0]`` items via
    the pusher's vpn_iface branch, matching the vpn_traffic resolver."""
    spec = TopologySpec(
        clients=[
            ClientSpec(
                name="acme",
                cities=[
                    CitySpec(
                        location="L",
                        city="C",
                        blocks=[
                            RouterPrimitive(),
                            ServerGroupPrimitive(
                                count=1,
                                role="vpn-server",
                                addressing="public",
                                vpn_localnet="10.0.0.0/24",
                            ),
                        ],
                    )
                ],
            )
        ]
    )
    records, keys_per_host = _push_and_collect_keys(spec)
    raws = _hosts_to_facts(records)
    enriched = _build_enrichment_pipeline().enrich(raws)
    vpn_server = next(
        h
        for h in enriched
        if h.raw.tags.get("automap.primitive") == ["server"]
        and "automap.vpn_localnet" in h.raw.tags
    )

    vpn = resolve_vpn_traffic_item_keys(vpn_server)
    assert vpn is not None
    in_key, out_key = vpn
    pusher_keys = keys_per_host[vpn_server.raw.host_id]
    assert in_key in pusher_keys, (in_key, pusher_keys)
    assert out_key in pusher_keys, (out_key, pusher_keys)


def test_pusher_creates_items_for_every_generated_host() -> None:
    """No silent host gets skipped — every host created by the generator
    receives at least the availability items from the pusher."""
    spec = TopologySpec(
        clients=[
            ClientSpec(
                name="acme",
                cities=[
                    CitySpec(
                        location="L",
                        city="C",
                        blocks=[
                            RouterPrimitive(os_type="linux"),
                            ServerGroupPrimitive(count=2, role="db", addressing="private"),
                        ],
                    )
                ],
            )
        ]
    )
    records, keys_per_host = _push_and_collect_keys(spec)
    assert len(records) == 3
    for record in records:
        host_id = record["host_id"]
        assert host_id in keys_per_host, f"no items created for {record['hostname']!r}"
        assert "synthetic.availability" in keys_per_host[host_id]
