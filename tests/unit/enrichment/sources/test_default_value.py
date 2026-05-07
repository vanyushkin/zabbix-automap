from __future__ import annotations

from zabbix_automap.enrichment.sources.default_value import (
    DefaultValueConfig,
    DefaultValueSource,
)

from tests.fixtures.monitoring import build_facts


def test_always_returns_default() -> None:
    src = DefaultValueSource(DefaultValueConfig(value="Unknown"))
    rf1 = src.resolve(build_facts(technical_name="anything"))
    rf2 = src.resolve(build_facts(technical_name="something-else"))
    assert rf1 is not None and rf1.value == "Unknown"
    assert rf2 is not None and rf2.value == "Unknown"


def test_low_confidence_by_default() -> None:
    src = DefaultValueSource(DefaultValueConfig(value="Unknown"))
    rf = src.resolve(build_facts())
    assert rf is not None
    assert rf.confidence == 0.1


def test_source_label() -> None:
    src = DefaultValueSource(DefaultValueConfig(value="X"))
    rf = src.resolve(build_facts())
    assert rf is not None
    assert rf.source == "default"
