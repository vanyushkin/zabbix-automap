from __future__ import annotations

from zabbix_automap.enrichment.peers import PeerResolver, PeerResolverConfig
from zabbix_automap.enrichment.pipeline import EnrichmentPipeline
from zabbix_automap.enrichment.resolver import FieldResolver
from zabbix_automap.enrichment.sources.host_group import HostGroupConfig, HostGroupSource
from zabbix_automap.enrichment.sources.inventory_field import (
    InventoryFieldConfig,
    InventoryFieldSource,
)
from zabbix_automap.enrichment.sources.tag_namespace import (
    TagNamespaceConfig,
    TagNamespaceSource,
)

from tests.fixtures.monitoring import build_facts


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
                InventoryFieldSource(
                    InventoryFieldConfig(field="host_networks", format="csv")
                )
            ]
        ),
        peer_resolver=PeerResolver(PeerResolverConfig()),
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
    assert len(enriched.peers) == 1
    assert enriched.peers[0].value == "router-spb"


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
    assert enriched.peers == []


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
