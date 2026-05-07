from __future__ import annotations

from zabbix_automap.enrichment.sources.yaml_override import (
    YamlOverrideConfig,
    YamlOverrideSource,
)

from tests.fixtures.monitoring import build_facts


def test_per_host_override() -> None:
    src = YamlOverrideSource(
        YamlOverrideConfig(overrides={"router-mos-00": "Moscow"})
    )
    host = build_facts(technical_name="router-mos-00")
    rf = src.resolve(host)
    assert rf is not None
    assert rf.value == "Moscow"
    assert rf.source == "yaml_override"
    assert rf.confidence == 1.0


def test_no_override_returns_none() -> None:
    src = YamlOverrideSource(YamlOverrideConfig(overrides={"router-mos-00": "Moscow"}))
    host = build_facts(technical_name="router-spb-00")
    assert src.resolve(host) is None


def test_empty_overrides() -> None:
    src = YamlOverrideSource(YamlOverrideConfig())
    host = build_facts(technical_name="anything")
    assert src.resolve(host) is None
