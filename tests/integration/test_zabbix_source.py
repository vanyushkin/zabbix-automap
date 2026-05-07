"""Integration tests for ZabbixMonitoringSource API contract.

These tests run against a real Zabbix instance (provided by docker-compose.test.yml).
They verify that our adapter's payloads/expectations match the actual Zabbix 7.x API,
which is the area we have historically gotten wrong (selectInventory, item.get search,
usermacro inheritance, etc.).
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from zabbix_utils import ZabbixAPI
from zabbix_utils.exceptions import APIRequestError, ProcessingError

from zabbix_automap.sources.base import HostQuery
from zabbix_automap.sources.zabbix import ZabbixMonitoringSource


@pytest.fixture
def source(zapi: ZabbixAPI) -> ZabbixMonitoringSource:
    return ZabbixMonitoringSource(zapi=zapi)


@pytest.fixture
def test_group(zapi: ZabbixAPI) -> Generator[str, None, None]:
    resp = zapi.hostgroup.create(name="test-zabbix-source")
    group_id = str(resp["groupids"][0])
    yield group_id
    try:
        zapi.hostgroup.delete(group_id)
    except (APIRequestError, ProcessingError):
        # Cleanup-phase: group may already be gone or have lingering hosts.
        # Test_finished outcomes are not affected by teardown failure.
        pass


def _create_test_host(
    zapi: ZabbixAPI,
    *,
    group_id: str,
    name: str,
    ip: str = "10.99.99.1",
    inventory: dict[str, str] | None = None,
    macros: list[dict[str, str]] | None = None,
) -> str:
    payload: dict[str, object] = {
        "host": name,
        "interfaces": [
            {"type": 1, "main": 1, "useip": 1, "ip": ip, "dns": "", "port": "10050"}
        ],
        "groups": [{"groupid": group_id}],
    }
    if inventory:
        payload["inventory_mode"] = 0
        payload["inventory"] = inventory
    if macros:
        payload["macros"] = macros
    resp = zapi.host.create(**payload)
    return str(resp["hostids"][0])


def test_health_check_against_live_zabbix(source: ZabbixMonitoringSource) -> None:
    h = source.health_check()
    assert h.available is True
    assert h.version
    assert h.latency_ms >= 0


def test_fetch_hosts_returns_inventory_extend(
    source: ZabbixMonitoringSource, zapi: ZabbixAPI, test_group: str
) -> None:
    """Verify selectInventory='extend' returns full inventory dict."""
    host_id = _create_test_host(
        zapi,
        group_id=test_group,
        name="test-fetch-inventory",
        inventory={"site_city": "TestCity", "location": "TestLocation"},
    )
    try:
        results = source.fetch_hosts(HostQuery(groups=["test-zabbix-source"]))
        assert len(results) == 1
        assert results[0].inventory.get("site_city") == "TestCity"
        assert results[0].inventory.get("location") == "TestLocation"
    finally:
        zapi.host.delete(host_id)


def test_fetch_items_batched(
    source: ZabbixMonitoringSource, zapi: ZabbixAPI, test_group: str
) -> None:
    """Verify fetch_items returns matching items in ONE batched call."""
    host_id = _create_test_host(zapi, group_id=test_group, name="test-fetch-items")
    try:
        zapi.item.create(
            hostid=host_id,
            name="eth0 in",
            key_="net.if.in[eth0]",
            type=2,
            value_type=3,
            units="bps",
        )
        zapi.item.create(
            hostid=host_id,
            name="root size",
            key_="vfs.fs.size[/]",
            type=2,
            value_type=3,
            units="B",
        )

        result = source.fetch_items(host_ids=[host_id], key_prefixes=["net.if.in["])

        assert host_id in result
        assert len(result[host_id]) == 1
        assert result[host_id][0].key == "net.if.in[eth0]"
        assert result[host_id][0].units == "bps"
    finally:
        zapi.host.delete(host_id)


def test_resolve_macro_returns_value(
    source: ZabbixMonitoringSource, zapi: ZabbixAPI, test_group: str
) -> None:
    """Verify resolve_macro reads host-level macros."""
    host_id = _create_test_host(
        zapi,
        group_id=test_group,
        name="test-macro-host",
        macros=[{"macro": "{$LINK_IF}", "value": "eth0"}],
    )
    try:
        assert source.resolve_macro(host_id, "{$LINK_IF}") == "eth0"
        assert source.resolve_macro(host_id, "{$NONEXISTENT}") is None
    finally:
        zapi.host.delete(host_id)


def test_fetch_hosts_filters_by_tags(
    source: ZabbixMonitoringSource, zapi: ZabbixAPI, test_group: str
) -> None:
    """Verify tag filter narrows to hosts with matching tags."""
    host_a = _create_test_host(zapi, group_id=test_group, name="test-tag-a")
    host_b = _create_test_host(zapi, group_id=test_group, name="test-tag-b", ip="10.99.99.2")
    try:
        zapi.host.update(hostid=host_a, tags=[{"tag": "client", "value": "acme"}])
        zapi.host.update(hostid=host_b, tags=[{"tag": "client", "value": "globex"}])

        results = source.fetch_hosts(
            HostQuery(groups=["test-zabbix-source"], tags={"client": ["acme"]})
        )
        assert len(results) == 1
        assert results[0].technical_name == "test-tag-a"
    finally:
        zapi.host.delete(host_a)
        zapi.host.delete(host_b)
