from __future__ import annotations

from zabbix_automap.enrichment.sources.tag_namespace import (
    TagNamespaceConfig,
    TagNamespaceSource,
)

from tests.fixtures.monitoring import build_facts


def test_resolves_single_value() -> None:
    src = TagNamespaceSource(TagNamespaceConfig(tag="role"))
    host = build_facts(tags={"role": ["router"]})
    rf = src.resolve(host)
    assert rf is not None
    assert rf.value == frozenset({"router"})
    assert rf.source == "tag.role"


def test_resolves_multi_valued_tag() -> None:
    src = TagNamespaceSource(TagNamespaceConfig(tag="client"))
    host = build_facts(tags={"client": ["acme", "globex", "third"]})
    rf = src.resolve(host)
    assert rf is not None
    assert rf.value == frozenset({"acme", "globex", "third"})


def test_returns_none_when_tag_absent() -> None:
    src = TagNamespaceSource(TagNamespaceConfig(tag="client"))
    host = build_facts(tags={})
    assert src.resolve(host) is None


def test_returns_none_when_tag_value_list_empty() -> None:
    src = TagNamespaceSource(TagNamespaceConfig(tag="client"))
    host = build_facts(tags={"client": []})
    assert src.resolve(host) is None
