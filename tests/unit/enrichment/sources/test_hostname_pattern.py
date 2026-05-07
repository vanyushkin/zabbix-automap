from __future__ import annotations

from zabbix_automap.enrichment.sources.hostname_pattern import (
    HostnamePatternConfig,
    HostnamePatternSource,
)

from tests.fixtures.monitoring import build_facts


def test_extracts_named_group() -> None:
    src = HostnamePatternSource(
        HostnamePatternConfig(
            pattern=r"^[a-z]+-(?P<city>[a-z]+)-\d+$",
            capture_group="city",
        )
    )
    host = build_facts(technical_name="router-msk-01")
    rf = src.resolve(host)
    assert rf is not None
    assert rf.value == "msk"
    assert rf.source == "hostname_pattern.city"


def test_uses_value_map() -> None:
    src = HostnamePatternSource(
        HostnamePatternConfig(
            pattern=r"^[a-z]+-(?P<city>[a-z]+)-\d+$",
            capture_group="city",
            map={"msk": "Moscow", "spb": "St.Petersburg"},
        )
    )
    host = build_facts(technical_name="router-msk-01")
    rf = src.resolve(host)
    assert rf is not None
    assert rf.value == "Moscow"


def test_returns_none_when_pattern_doesnt_match() -> None:
    src = HostnamePatternSource(
        HostnamePatternConfig(pattern=r"^[a-z]+-(?P<city>[a-z]+)-\d+$", capture_group="city")
    )
    host = build_facts(technical_name="some-totally-different-name")
    assert src.resolve(host) is None
