from __future__ import annotations

from zabbix_automap.enrichment.sources.host_group import HostGroupConfig, HostGroupSource

from tests.fixtures.monitoring import build_facts


def test_maps_group_to_role() -> None:
    src = HostGroupSource(
        HostGroupConfig(map={"Routers": "router", "Hypervisors": "hypervisor"})
    )
    host = build_facts(groups=["Routers"])
    rf = src.resolve(host)
    assert rf is not None
    assert rf.value == "router"
    assert rf.source == "host_group.Routers"


def test_first_match_wins() -> None:
    src = HostGroupSource(HostGroupConfig(map={"A": "a-value", "B": "b-value"}))
    host = build_facts(groups=["A", "B"])
    rf = src.resolve(host)
    assert rf is not None
    assert rf.value == "a-value"


def test_returns_none_when_no_group_in_map() -> None:
    src = HostGroupSource(HostGroupConfig(map={"Routers": "router"}))
    host = build_facts(groups=["Servers"])
    assert src.resolve(host) is None


def test_returns_none_when_no_groups() -> None:
    src = HostGroupSource(HostGroupConfig(map={"Routers": "router"}))
    host = build_facts(groups=[])
    assert src.resolve(host) is None
