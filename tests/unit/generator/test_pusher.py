from __future__ import annotations

from typing import Any, cast
from unittest.mock import MagicMock

from zabbix_automap.generator.metrics.pusher import MetricsPusher
from zabbix_automap.generator.metrics.schema import PARTITION_TOTAL_BYTES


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
