from __future__ import annotations

from typing import Any, cast
from unittest.mock import MagicMock

import pytest

from zabbix_automap.generator.metrics.pusher import MetricsPusher
from zabbix_automap.generator.metrics.schema import PARTITION_TOTAL_BYTES


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip the production config-cache wait so unit tests stay fast."""
    monkeypatch.setattr("zabbix_automap.generator.metrics.pusher.time.sleep", lambda _s: None)


def _make_zapi(
    hosts: list[dict[str, Any]] | None = None,
    items: list[dict[str, Any]] | None = None,
) -> MagicMock:
    zapi = MagicMock()
    zapi.host.get.return_value = hosts or [
        {"hostid": "10", "host": "vm-mos-00-01", "inventory": {"os": "Linux"}}
    ]
    zapi.item.get.return_value = items or []
    zapi.item.create.return_value = {"itemids": ["100", "101"]}
    return zapi


class TestMetricsPusherEnsureItems:
    def test_creates_disk_items_for_linux_host(self) -> None:
        zapi = _make_zapi()
        pusher = MetricsPusher(zapi, seed=0, tag_prefix="test")
        pusher.push_snapshot()
        create_calls = zapi.item.create.call_args_list
        assert create_calls, "item.create should have been called"
        all_keys: list[str] = []
        for c in create_calls:
            items_arg = c.args[0] if c.args else c.kwargs.get("items", [])
            all_keys.extend(i["key_"] for i in items_arg)
        assert any("vfs.fs.size" in k for k in all_keys), "Disk size items should be created"

    def test_creates_net_items_for_linux_host(self) -> None:
        zapi = _make_zapi()
        pusher = MetricsPusher(zapi, seed=0, tag_prefix="test")
        pusher.push_snapshot()
        all_keys: list[str] = []
        for c in zapi.item.create.call_args_list:
            items_arg = c.args[0] if c.args else c.kwargs.get("items", [])
            all_keys.extend(i["key_"] for i in items_arg)
        assert any("net.if." in k for k in all_keys), "Network interface items should be created"

    def test_skips_existing_items(self) -> None:
        existing = [
            {"key_": "vfs.fs.size[/,used]", "hostid": "10"},
            {"key_": "vfs.fs.size[/,total]", "hostid": "10"},
        ]
        zapi = _make_zapi(items=existing)
        pusher = MetricsPusher(zapi, seed=0, tag_prefix="test")
        pusher.push_snapshot()
        all_keys: list[str] = []
        for c in zapi.item.create.call_args_list:
            items_arg = c.args[0] if c.args else c.kwargs.get("items", [])
            all_keys.extend(i["key_"] for i in items_arg)
        assert "vfs.fs.size[/,used]" not in all_keys
        assert "vfs.fs.size[/,total]" not in all_keys


class TestMetricsPusherValues:
    def _get_pushed_values(self, zapi: MagicMock) -> list[dict[str, str]]:
        assert zapi.history.push.called
        return cast(list[dict[str, str]], zapi.history.push.call_args.args[0])

    def test_push_calls_history_push(self) -> None:
        items = [
            {"itemid": "100", "key_": "vfs.fs.size[/,used]", "hostid": "10", "value_type": "3"},
        ]
        zapi = _make_zapi(items=items)
        MetricsPusher(zapi, seed=0, tag_prefix="test").push_snapshot()
        assert zapi.history.push.called

    def test_disk_critical_scenario_produces_high_value(self) -> None:
        # vm-test-019 at seed=100 → disk_critical, affected_index=0 → "/" partition
        items = [
            {"itemid": "100", "key_": "vfs.fs.size[/,used]", "hostid": "10", "value_type": "3"},
        ]
        zapi = _make_zapi(items=items)
        hosts = [{"hostid": "10", "host": "vm-test-019", "inventory": {"os": "Linux"}}]
        zapi.host.get.return_value = hosts
        pusher = MetricsPusher(zapi, seed=100, tag_prefix="test")
        pusher.push_snapshot()
        pushed = self._get_pushed_values(zapi)
        # disk_critical → should be > 70% of total
        disk_val = int(pushed[0]["value"])
        assert disk_val >= int(PARTITION_TOTAL_BYTES * 0.70)

    def test_seed0_produces_healthy_disk_values(self) -> None:
        items = [
            {"itemid": "100", "key_": "vfs.fs.size[/,used]", "hostid": "10", "value_type": "3"},
        ]
        zapi = _make_zapi(items=items)
        MetricsPusher(zapi, seed=0, tag_prefix="test").push_snapshot()
        pushed = self._get_pushed_values(zapi)
        disk_val = int(pushed[0]["value"])
        assert disk_val <= int(PARTITION_TOTAL_BYTES * 0.65)


def _all_created_keys(zapi: MagicMock) -> list[str]:
    keys: list[str] = []
    for c in zapi.item.create.call_args_list:
        items_arg = c.args[0] if c.args else c.kwargs.get("items", [])
        keys.extend(i["key_"] for i in items_arg)
    return keys


_SNMP_HOST = {"hostid": "20", "host": "router-mos-00", "inventory": {"os": "Network Device"}}


class TestMetricsPusherSnmp:
    def test_no_vfs_items_for_snmp(self) -> None:
        zapi = _make_zapi(hosts=[_SNMP_HOST])
        MetricsPusher(zapi, seed=0, tag_prefix="test").push_snapshot()
        keys = _all_created_keys(zapi)
        assert not any("vfs.fs." in k for k in keys)
        assert not any("proc.num[" in k for k in keys)

    def test_status_items_created_for_snmp(self) -> None:
        zapi = _make_zapi(hosts=[_SNMP_HOST])
        MetricsPusher(zapi, seed=0, tag_prefix="test").push_snapshot()
        keys = _all_created_keys(zapi)
        assert "net.if.status[ether1]" in keys
        assert "net.if.status[ether2]" in keys

    def test_link_down_status2_and_low_traffic(self) -> None:
        items = [
            {"itemid": "200", "key_": "net.if.status[ether1]", "hostid": "20", "value_type": "3"},
            {"itemid": "201", "key_": "net.if.in[ether1]", "hostid": "20", "value_type": "3"},
            {"itemid": "202", "key_": "net.if.out[ether1]", "hostid": "20", "value_type": "3"},
        ]
        zapi = _make_zapi(hosts=[_SNMP_HOST], items=items)
        pusher = MetricsPusher(zapi, seed=0, tag_prefix="test")
        from zabbix_automap.generator.metrics.scenario import Scenario

        pusher._engine.scenario_for = (  # type: ignore[method-assign]
            lambda hostname, os_type="linux": Scenario(type="link_down", affected_index=0)
        )
        pusher.push_snapshot()
        pushed = {p["itemid"]: int(p["value"]) for p in zapi.history.push.call_args.args[0]}
        assert pushed["200"] == 2  # link status = down
        assert pushed["201"] < 5_000_000  # < 0.5% of 1 Gbps

    def test_net_saturated_snmp_drives_high_traffic(self) -> None:
        items = [
            {"itemid": "201", "key_": "net.if.in[ether1]", "hostid": "20", "value_type": "3"},
        ]
        zapi = _make_zapi(hosts=[_SNMP_HOST], items=items)
        pusher = MetricsPusher(zapi, seed=0, tag_prefix="test")
        from zabbix_automap.generator.metrics.scenario import Scenario

        pusher._engine.scenario_for = (  # type: ignore[method-assign]
            lambda hostname, os_type="linux": Scenario(type="net_saturated", affected_index=0)
        )
        pusher.push_snapshot()
        pushed = {p["itemid"]: int(p["value"]) for p in zapi.history.push.call_args.args[0]}
        assert pushed["201"] > 900_000_000  # > 90% of 1 Gbps


_VPN_LINUX_HOST = {
    "hostid": "30",
    "host": "srv-fra-vpn-00",
    "inventory": {"os": "Linux"},
    "tags": [{"tag": "automap.vpn_localnet", "value": "10.0.0.0/24"}],
}

_VPN_WINDOWS_HOST = {
    "hostid": "31",
    "host": "srv-fra-vpn-01",
    "inventory": {"os": "Windows Server 2019"},
    "tags": [{"tag": "automap.vpn_localnet", "value": "10.0.0.0/24"}],
}

_PLAIN_LINUX_HOST = {
    "hostid": "32",
    "host": "srv-spb-00",
    "inventory": {"os": "Linux"},
    "tags": [],
}


class TestMetricsPusherVpnInterfaceItems:
    """The pusher must create the same tunnel-interface items the
    ``vpn_traffic_items`` resolver looks for. Otherwise prefetch returns
    no refs and the dashed VPN link's label drops the throughput line."""

    def test_linux_vpn_host_gets_tun0_items(self) -> None:
        zapi = _make_zapi(hosts=[_VPN_LINUX_HOST])
        MetricsPusher(zapi, seed=0, tag_prefix="test").push_snapshot()
        keys = _all_created_keys(zapi)
        assert "net.if.in[tun0]" in keys
        assert "net.if.out[tun0]" in keys

    def test_windows_vpn_host_gets_Tunnel0_items(self) -> None:
        zapi = _make_zapi(hosts=[_VPN_WINDOWS_HOST])
        MetricsPusher(zapi, seed=0, tag_prefix="test").push_snapshot()
        keys = _all_created_keys(zapi)
        assert "net.if.in[Tunnel0]" in keys
        assert "net.if.out[Tunnel0]" in keys

    def test_plain_host_gets_no_tunnel_items(self) -> None:
        """Hosts without the VPN tag must not gain a phantom tunnel iface."""
        zapi = _make_zapi(hosts=[_PLAIN_LINUX_HOST])
        MetricsPusher(zapi, seed=0, tag_prefix="test").push_snapshot()
        keys = _all_created_keys(zapi)
        assert "net.if.in[tun0]" not in keys
        assert "net.if.in[Tunnel0]" not in keys

    def test_snmp_host_with_vpn_tag_gets_no_tunnel_items(self) -> None:
        """SNMP devices intentionally don't get a tunnel iface — the
        synthetic VPN endpoint shape is agent-mode only, mirroring the
        resolver in zabbix_automap.sources.vpn_traffic_items."""
        snmp_vpn = {
            **_SNMP_HOST,
            "tags": [{"tag": "automap.vpn_localnet", "value": "10.0.0.0/24"}],
        }
        zapi = _make_zapi(hosts=[snmp_vpn])
        MetricsPusher(zapi, seed=0, tag_prefix="test").push_snapshot()
        keys = _all_created_keys(zapi)
        assert "net.if.in[tun0]" not in keys
        assert "net.if.in[Tunnel0]" not in keys

    def test_existing_tunnel_items_are_skipped(self) -> None:
        """Re-running on a host that already has the tunnel items must
        not duplicate them."""
        existing = [
            {"key_": "net.if.in[tun0]", "hostid": "30"},
            {"key_": "net.if.out[tun0]", "hostid": "30"},
        ]
        zapi = _make_zapi(hosts=[_VPN_LINUX_HOST], items=existing)
        MetricsPusher(zapi, seed=0, tag_prefix="test").push_snapshot()
        keys = _all_created_keys(zapi)
        assert "net.if.in[tun0]" not in keys
        assert "net.if.out[tun0]" not in keys
