from __future__ import annotations

from zabbix_automap.contracts import HostItem
from zabbix_automap.sources._testing import FakeMonitoringSource
from zabbix_automap.sources.base import HostQuery, MonitoringSource

from tests.fixtures.monitoring import build_facts


def test_implements_protocol() -> None:
    src = FakeMonitoringSource(hosts=[])
    assert isinstance(src, MonitoringSource)


def test_fetch_hosts_returns_provided() -> None:
    h1 = build_facts(host_id="1", technical_name="a", groups=["Routers"])
    h2 = build_facts(host_id="2", technical_name="b", groups=["Servers"])
    src = FakeMonitoringSource(hosts=[h1, h2])

    result = src.fetch_hosts(HostQuery())
    assert len(result) == 2


def test_fetch_hosts_filters_by_group() -> None:
    h1 = build_facts(host_id="1", technical_name="a", groups=["Routers"])
    h2 = build_facts(host_id="2", technical_name="b", groups=["Servers"])
    src = FakeMonitoringSource(hosts=[h1, h2])

    result = src.fetch_hosts(HostQuery(groups=["Routers"]))
    assert len(result) == 1
    assert result[0].host_id == "1"


def test_fetch_hosts_filters_by_tag() -> None:
    h1 = build_facts(host_id="1", tags={"client": ["acme"]})
    h2 = build_facts(host_id="2", tags={"client": ["globex"]})
    src = FakeMonitoringSource(hosts=[h1, h2])

    result = src.fetch_hosts(HostQuery(tags={"client": ["acme"]}))
    assert len(result) == 1
    assert result[0].host_id == "1"


def test_fetch_items_returns_per_host() -> None:
    item1 = HostItem(item_id="i1", key="net.if.in[eth0]", units="bps")
    item2 = HostItem(item_id="i2", key="vfs.fs.size[/]", units="B")
    h1 = build_facts(host_id="1", items=[item1, item2])
    src = FakeMonitoringSource(hosts=[h1])

    result = src.fetch_items(host_ids=["1"], key_prefixes=["net.if.in["])
    assert "1" in result
    assert len(result["1"]) == 1
    assert result["1"][0].key == "net.if.in[eth0]"


def test_fetch_items_skips_unmatched_hosts() -> None:
    item = HostItem(item_id="i1", key="net.if.in[eth0]", units="bps")
    h1 = build_facts(host_id="1", items=[item])
    src = FakeMonitoringSource(hosts=[h1])

    result = src.fetch_items(host_ids=["999"], key_prefixes=["net.if.in["])
    assert result == {}


def test_resolve_macro_returns_value() -> None:
    h = build_facts(host_id="1", macros={"{$LINK_IF}": "eth0"})
    src = FakeMonitoringSource(hosts=[h])

    assert src.resolve_macro("1", "{$LINK_IF}") == "eth0"
    assert src.resolve_macro("1", "{$NONEXISTENT}") is None
    assert src.resolve_macro("999", "{$LINK_IF}") is None


def test_health_check() -> None:
    src = FakeMonitoringSource(hosts=[])
    h = src.health_check()
    assert h.available is True
    assert h.version == "fake-1.0"
