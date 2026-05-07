from __future__ import annotations

from zabbix_automap.enrichment.sources.macro import MacroConfig, MacroSource

from tests.fixtures.monitoring import build_facts


def test_resolves_macro_value() -> None:
    src = MacroSource(MacroConfig(macro="{$LINK_IF}"))
    host = build_facts(macros={"{$LINK_IF}": "eth0"})
    rf = src.resolve(host)
    assert rf is not None
    assert rf.value == "eth0"
    assert rf.source == "macro.{$LINK_IF}"


def test_returns_none_when_absent() -> None:
    src = MacroSource(MacroConfig(macro="{$NONEXISTENT}"))
    host = build_facts(macros={"{$LINK_IF}": "eth0"})
    assert src.resolve(host) is None


def test_csv_format_for_macros() -> None:
    src = MacroSource(MacroConfig(macro="{$AUTOMAP_NETWORKS}", format="csv"))
    host = build_facts(macros={"{$AUTOMAP_NETWORKS}": "10.0.0.0/24, 10.0.1.0/24"})
    rf = src.resolve(host)
    assert rf is not None
    assert rf.value == ["10.0.0.0/24", "10.0.1.0/24"]
