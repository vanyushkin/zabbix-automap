from __future__ import annotations

import logging

import pytest

from tests.fixtures.monitoring import build_facts
from zabbix_automap.contracts import ResolvedField
from zabbix_automap.contracts.enriched import EnrichedHost
from zabbix_automap.contracts.facts import RawHostFacts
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


def _build_pipeline() -> EnrichmentPipeline:
    return EnrichmentPipeline(
        location_resolver=FieldResolver(
            sources=[InventoryFieldSource(InventoryFieldConfig(field="location"))]
        ),
        city_resolver=FieldResolver(
            sources=[InventoryFieldSource(InventoryFieldConfig(field="site_city"))]
        ),
        role_resolver=FieldResolver(
            sources=[
                HostGroupSource(
                    HostGroupConfig(map={"Routers": "router", "Hypervisors": "hypervisor"})
                )
            ]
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
            sources=[
                MacroSource(MacroConfig(macro="{$AUTOMAP_PEER}")),
                MacroSource(MacroConfig(macro="{$AUTOMAP_PEER_2}")),
            ],
            multi=True,
        ),
    )


def test_enriches_typical_host() -> None:
    pipeline = _build_pipeline()
    raw = build_facts(
        host_id="42",
        technical_name="router-mos-00",
        inventory={
            "location": "Russia",
            "site_city": "Moscow",
            "host_networks": "10.0.0.0/24, 10.0.1.0/24",
        },
        groups=["Routers"],
        tags={"client": ["acme", "globex"]},
        macros={"{$AUTOMAP_PEER}": "router-spb"},
    )

    [enriched] = pipeline.enrich([raw])

    assert enriched.location is not None and enriched.location.value == "Russia"
    assert enriched.city is not None and enriched.city.value == "Moscow"
    assert enriched.role is not None and enriched.role.value == "router"
    assert enriched.clients.value == frozenset({"acme", "globex"})
    assert enriched.networks.value == ["10.0.0.0/24", "10.0.1.0/24"]
    assert enriched.peers.value == frozenset({"router-spb"})


def test_unresolved_fields_become_none() -> None:
    pipeline = _build_pipeline()
    raw = build_facts(host_id="1", technical_name="lonely-host")
    [enriched] = pipeline.enrich([raw])

    assert enriched.location is None
    assert enriched.city is None
    assert enriched.role is None
    assert enriched.segment is None
    assert enriched.clients.value == frozenset()
    assert enriched.networks.value == []
    assert enriched.peers.value == frozenset()


def test_enriches_multiple_hosts() -> None:
    pipeline = _build_pipeline()
    raws = [
        build_facts(host_id="1", inventory={"site_city": "Moscow"}),
        build_facts(host_id="2", inventory={"site_city": "Frankfurt"}),
    ]
    enriched = pipeline.enrich(raws)
    assert len(enriched) == 2
    assert enriched[0].city is not None and enriched[0].city.value == "Moscow"
    assert enriched[1].city is not None and enriched[1].city.value == "Frankfurt"


def test_provenance_carries_through() -> None:
    pipeline = _build_pipeline()
    raw = build_facts(inventory={"site_city": "Moscow"})
    [enriched] = pipeline.enrich([raw])
    assert enriched.city is not None
    assert enriched.city.source == "inventory.site_city"
    assert enriched.city.confidence == 0.9


class TestPeersAsFrozenset:
    def test_peers_is_resolved_field_of_frozenset(self) -> None:
        peers_resolver = FieldResolver(
            sources=[
                MacroSource(MacroConfig(macro="{$AUTOMAP_PEER}")),
                MacroSource(MacroConfig(macro="{$AUTOMAP_PEER_2}")),
            ],
            multi=True,
        )
        clients_resolver = FieldResolver(sources=[], multi=True)
        pipeline = EnrichmentPipeline(
            location_resolver=None,
            city_resolver=None,
            role_resolver=None,
            segment_resolver=None,
            clients_resolver=clients_resolver,
            networks_resolver=None,
            peers_resolver=peers_resolver,
        )
        raw = RawHostFacts(
            source="t",
            host_id="1",
            technical_name="r1",
            display_name="r1",
            macros={"{$AUTOMAP_PEER}": "r2", "{$AUTOMAP_PEER_2}": "r3"},
        )
        [enriched] = pipeline.enrich([raw])
        assert isinstance(enriched, EnrichedHost)
        assert enriched.peers.value == frozenset({"r2", "r3"})


class TestCoerceWarnings:
    def test_coerce_to_str_logs_warning_on_non_str(self, caplog: pytest.LogCaptureFixture) -> None:
        rf: ResolvedField[object] = ResolvedField(value=42, source="test", confidence=1.0)
        with caplog.at_level(logging.WARNING):
            result = EnrichmentPipeline._coerce_to_str(rf, host_id="42", field_name="role")
        assert result is None
        assert any("expected str, got int" in r.message for r in caplog.records)

    def test_coerce_to_frozenset_logs_warning_on_wrong_type(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        rf: ResolvedField[object] = ResolvedField(
            value="not a frozenset", source="test", confidence=1.0
        )
        with caplog.at_level(logging.WARNING):
            result = EnrichmentPipeline._coerce_to_frozenset(rf, host_id="42", field_name="clients")
        assert result.value == frozenset()
        assert any("expected frozenset" in r.message for r in caplog.records)
