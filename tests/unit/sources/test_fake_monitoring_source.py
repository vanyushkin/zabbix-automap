"""Tests for FakeMonitoringSource.fetch_items behavior."""

from __future__ import annotations

from zabbix_automap.contracts import HostItem, RawHostFacts
from zabbix_automap.sources._testing import FakeMonitoringSource


def _host(host_id: str, items: list[HostItem]) -> RawHostFacts:
    return RawHostFacts(
        source="fake",
        host_id=host_id,
        technical_name=f"h-{host_id}",
        display_name=f"h-{host_id}",
        interfaces=[],
        inventory={},
        tags={},
        macros={},
        groups=[],
        items=items,
    )


def test_fetch_items_returns_configured_items_per_host() -> None:
    fake = FakeMonitoringSource(
        hosts=[
            _host("1", [HostItem(item_id="i1", key="net.if.in[eth0]", units="bps")]),
            _host("2", [HostItem(item_id="i2", key="net.if.in[eth1]", units="bps")]),
        ]
    )
    out = fake.fetch_items(host_ids=["1", "2"], key_prefixes=["net.if.in"])
    assert {h: [it.key for it in items] for h, items in out.items()} == {
        "1": ["net.if.in[eth0]"],
        "2": ["net.if.in[eth1]"],
    }


def test_fetch_items_filters_by_key_prefix() -> None:
    fake = FakeMonitoringSource(
        hosts=[
            _host(
                "1",
                [
                    HostItem(item_id="i1", key="net.if.in[eth0]", units="bps"),
                    HostItem(item_id="i2", key="cpu.util", units="%"),
                ],
            ),
        ]
    )
    out = fake.fetch_items(host_ids=["1"], key_prefixes=["net.if.in"])
    assert [it.key for it in out["1"]] == ["net.if.in[eth0]"]


def test_fetch_items_unknown_host_yields_no_entry() -> None:
    fake = FakeMonitoringSource(hosts=[])
    assert fake.fetch_items(host_ids=["999"], key_prefixes=["net"]) == {}


def test_fetch_items_empty_host_ids_returns_empty() -> None:
    fake = FakeMonitoringSource(
        hosts=[
            _host("1", [HostItem(item_id="i1", key="net.if.in[eth0]", units="bps")]),
        ]
    )
    assert fake.fetch_items(host_ids=[], key_prefixes=["net"]) == {}


def test_fetch_items_multiple_prefixes_matched_in_or() -> None:
    fake = FakeMonitoringSource(
        hosts=[
            _host(
                "1",
                [
                    HostItem(item_id="a", key="net.if.in[eth0]", units="bps"),
                    HostItem(item_id="b", key="net.if.out[eth0]", units="bps"),
                    HostItem(item_id="c", key="cpu.util", units="%"),
                ],
            ),
        ]
    )
    out = fake.fetch_items(host_ids=["1"], key_prefixes=["net.if.in", "net.if.out"])
    keys = sorted(it.key for it in out["1"])
    assert keys == ["net.if.in[eth0]", "net.if.out[eth0]"]
