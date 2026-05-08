"""Unit tests for ZabbixMonitoringSource — boundary marshalling between the
zabbix_utils API shape and our typed RawHostFacts contract."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from zabbix_automap.sources.base import HostQuery
from zabbix_automap.sources.zabbix import ZabbixMonitoringSource


def _api_host(**overrides: Any) -> dict[str, Any]:
    """Build a host.get response dict with sensible defaults."""
    base: dict[str, Any] = {
        "hostid": "1",
        "host": "vm-x",
        "name": "vm-x",
        "interfaces": [],
        "inventory": {},
        "tags": [],
        "macros": [],
        "inheritedMacros": [],
        "hostgroups": [],
    }
    base.update(overrides)
    return base


def test_fetch_hosts_requests_inheritedMacros() -> None:
    """``host.get`` is called with ``selectInheritedMacros`` so template-level
    macros surface in ``RawHostFacts.macros`` alongside host-level ones."""
    zapi = MagicMock()
    zapi.host.get.return_value = []

    ZabbixMonitoringSource(zapi=zapi).fetch_hosts(HostQuery())

    call_kwargs = zapi.host.get.call_args.kwargs
    assert call_kwargs.get("selectInheritedMacros") == ["macro", "value"]


def test_to_facts_merges_inherited_and_host_level_macros() -> None:
    """Inherited macros provide defaults; host-level entries override them."""
    zapi = MagicMock()
    zapi.host.get.return_value = [
        _api_host(
            inheritedMacros=[
                {"macro": "{$AUTOMAP_HOST_IF}", "value": "eth0"},
                {"macro": "{$ONLY_TEMPLATE}", "value": "templateval"},
            ],
            macros=[
                {"macro": "{$AUTOMAP_HOST_IF}", "value": "ens5"},
                {"macro": "{$ONLY_HOST}", "value": "hostval"},
            ],
        ),
    ]

    facts = ZabbixMonitoringSource(zapi=zapi).fetch_hosts(HostQuery())

    assert facts[0].macros == {
        "{$AUTOMAP_HOST_IF}": "ens5",  # host overrides template
        "{$ONLY_TEMPLATE}": "templateval",
        "{$ONLY_HOST}": "hostval",
    }


def test_to_facts_handles_missing_inheritedMacros_field() -> None:
    """Older Zabbix payloads without inheritedMacros must not break facts."""
    zapi = MagicMock()
    api_host = _api_host(macros=[{"macro": "{$X}", "value": "y"}])
    api_host.pop("inheritedMacros")
    zapi.host.get.return_value = [api_host]

    facts = ZabbixMonitoringSource(zapi=zapi).fetch_hosts(HostQuery())

    assert facts[0].macros == {"{$X}": "y"}
