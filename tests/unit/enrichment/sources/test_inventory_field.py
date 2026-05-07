from __future__ import annotations

from zabbix_automap.enrichment.sources.base import MetadataSource
from zabbix_automap.enrichment.sources.inventory_field import (
    InventoryFieldConfig,
    InventoryFieldSource,
)

from tests.fixtures.monitoring import build_facts


def test_implements_protocol() -> None:
    src = InventoryFieldSource(InventoryFieldConfig(field="site_city"))
    assert isinstance(src, MetadataSource)


def test_resolves_simple_field() -> None:
    src = InventoryFieldSource(InventoryFieldConfig(field="site_city"))
    host = build_facts(inventory={"site_city": "Moscow"})
    rf = src.resolve(host)
    assert rf is not None
    assert rf.value == "Moscow"
    assert rf.source == "inventory.site_city"
    assert rf.confidence == 0.9


def test_returns_none_when_field_absent() -> None:
    src = InventoryFieldSource(InventoryFieldConfig(field="site_city"))
    host = build_facts(inventory={})
    assert src.resolve(host) is None


def test_returns_none_when_field_empty() -> None:
    src = InventoryFieldSource(InventoryFieldConfig(field="site_city"))
    host = build_facts(inventory={"site_city": ""})
    assert src.resolve(host) is None


def test_csv_format_returns_list() -> None:
    src = InventoryFieldSource(InventoryFieldConfig(field="host_networks", format="csv"))
    host = build_facts(inventory={"host_networks": "10.0.0.0/24, 10.0.1.0/24, 10.0.2.0/24"})
    rf = src.resolve(host)
    assert rf is not None
    assert rf.value == ["10.0.0.0/24", "10.0.1.0/24", "10.0.2.0/24"]


def test_custom_confidence() -> None:
    src = InventoryFieldSource(
        InventoryFieldConfig(field="site_city", default_confidence=0.5)
    )
    host = build_facts(inventory={"site_city": "Moscow"})
    rf = src.resolve(host)
    assert rf is not None
    assert rf.confidence == 0.5
