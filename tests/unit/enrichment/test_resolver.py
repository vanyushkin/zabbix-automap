from __future__ import annotations

from zabbix_automap.enrichment.resolver import FieldResolver
from zabbix_automap.enrichment.sources.default_value import (
    DefaultValueConfig,
    DefaultValueSource,
)
from zabbix_automap.enrichment.sources.inventory_field import (
    InventoryFieldConfig,
    InventoryFieldSource,
)
from zabbix_automap.enrichment.sources.tag_namespace import (
    TagNamespaceConfig,
    TagNamespaceSource,
)

from tests.fixtures.monitoring import build_facts


def test_first_match_wins() -> None:
    inv = InventoryFieldSource(InventoryFieldConfig(field="site_city"))
    fallback = DefaultValueSource(DefaultValueConfig(value="Unknown"))
    resolver = FieldResolver(sources=[inv, fallback])

    host = build_facts(inventory={"site_city": "Moscow"})
    rf = resolver.resolve(host)
    assert rf is not None
    assert rf.value == "Moscow"
    assert rf.source == "inventory.site_city"


def test_falls_back_to_next_source() -> None:
    inv = InventoryFieldSource(InventoryFieldConfig(field="site_city"))
    fallback = DefaultValueSource(DefaultValueConfig(value="Unknown"))
    resolver = FieldResolver(sources=[inv, fallback])

    host = build_facts(inventory={})
    rf = resolver.resolve(host)
    assert rf is not None
    assert rf.value == "Unknown"


def test_returns_none_when_all_sources_fail() -> None:
    inv = InventoryFieldSource(InventoryFieldConfig(field="site_city"))
    resolver = FieldResolver(sources=[inv])

    host = build_facts(inventory={})
    assert resolver.resolve(host) is None


def test_multi_aggregates_frozensets() -> None:
    tag1 = TagNamespaceSource(TagNamespaceConfig(tag="client"))
    resolver = FieldResolver(sources=[tag1], multi=True)

    host = build_facts(tags={"client": ["acme", "globex"]})
    rf = resolver.resolve(host)
    assert rf is not None
    assert rf.value == frozenset({"acme", "globex"})


def test_multi_returns_none_when_no_matches() -> None:
    tag1 = TagNamespaceSource(TagNamespaceConfig(tag="client"))
    resolver = FieldResolver(sources=[tag1], multi=True)

    host = build_facts(tags={})
    assert resolver.resolve(host) is None
