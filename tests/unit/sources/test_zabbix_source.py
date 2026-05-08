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
        "parentTemplates": [],
        "hostgroups": [],
    }
    base.update(overrides)
    return base


def _zapi_returning(
    hosts: list[dict[str, Any]],
    template_macros: list[dict[str, Any]] | None = None,
) -> MagicMock:
    zapi = MagicMock()
    zapi.host.get.return_value = hosts
    zapi.usermacro.get.return_value = template_macros or []
    return zapi


def test_fetch_hosts_does_not_pass_unsupported_selectInheritedMacros() -> None:
    """``host.get`` does not accept ``selectInheritedMacros`` in Zabbix 7.x —
    inherited macros must be looked up via parentTemplates + usermacro.get."""
    zapi = _zapi_returning([])

    ZabbixMonitoringSource(zapi=zapi).fetch_hosts(HostQuery())

    call_kwargs = zapi.host.get.call_args.kwargs
    assert "selectInheritedMacros" not in call_kwargs


def test_fetch_hosts_requests_parentTemplates() -> None:
    """``host.get`` includes ``selectParentTemplates`` so we know which
    templates' macros to pull next."""
    zapi = _zapi_returning([])

    ZabbixMonitoringSource(zapi=zapi).fetch_hosts(HostQuery())

    call_kwargs = zapi.host.get.call_args.kwargs
    assert call_kwargs.get("selectParentTemplates") == ["templateid"]


def test_fetch_hosts_calls_usermacro_get_with_template_ids() -> None:
    """Inherited macros are fetched in one batch over the union of every
    host's linked-template ids."""
    zapi = _zapi_returning(
        hosts=[
            _api_host(hostid="10", parentTemplates=[{"templateid": "100"}]),
            _api_host(
                hostid="20",
                host="vm-y",
                parentTemplates=[{"templateid": "100"}, {"templateid": "200"}],
            ),
        ],
    )

    ZabbixMonitoringSource(zapi=zapi).fetch_hosts(HostQuery())

    zapi.usermacro.get.assert_called_once()
    call_kwargs = zapi.usermacro.get.call_args.kwargs
    assert sorted(call_kwargs["hostids"]) == ["100", "200"]
    assert "hostid" in call_kwargs["output"]


def test_fetch_hosts_skips_usermacro_call_when_no_templates_linked() -> None:
    """If no host has a linked template, don't make a useless usermacro.get."""
    zapi = _zapi_returning(hosts=[_api_host(parentTemplates=[])])

    ZabbixMonitoringSource(zapi=zapi).fetch_hosts(HostQuery())

    zapi.usermacro.get.assert_not_called()


def test_to_facts_merges_template_and_host_level_macros() -> None:
    """Template macros provide the defaults; host-level entries override them."""
    zapi = _zapi_returning(
        hosts=[
            _api_host(
                hostid="10",
                parentTemplates=[{"templateid": "100"}],
                macros=[
                    {"macro": "{$AUTOMAP_HOST_IF}", "value": "ens5"},
                    {"macro": "{$ONLY_HOST}", "value": "hostval"},
                ],
            ),
        ],
        template_macros=[
            {"hostid": "100", "macro": "{$AUTOMAP_HOST_IF}", "value": "eth0"},
            {"hostid": "100", "macro": "{$ONLY_TEMPLATE}", "value": "templateval"},
        ],
    )

    facts = ZabbixMonitoringSource(zapi=zapi).fetch_hosts(HostQuery())

    assert facts[0].macros == {
        "{$AUTOMAP_HOST_IF}": "ens5",  # host overrides template
        "{$ONLY_TEMPLATE}": "templateval",
        "{$ONLY_HOST}": "hostval",
    }


def test_to_facts_handles_host_without_linked_templates() -> None:
    """A host with no linked templates carries only its own host-level macros."""
    zapi = _zapi_returning(
        hosts=[
            _api_host(
                hostid="10",
                parentTemplates=[],
                macros=[{"macro": "{$X}", "value": "y"}],
            ),
        ],
    )

    facts = ZabbixMonitoringSource(zapi=zapi).fetch_hosts(HostQuery())

    assert facts[0].macros == {"{$X}": "y"}


def test_to_facts_attaches_template_macros_to_correct_host() -> None:
    """Template-inherited macros must route to hosts that link the template,
    not to hosts that don't."""
    zapi = _zapi_returning(
        hosts=[
            _api_host(hostid="10", parentTemplates=[{"templateid": "100"}]),
            _api_host(
                hostid="20",
                host="vm-y",
                parentTemplates=[{"templateid": "200"}],
            ),
        ],
        template_macros=[
            {"hostid": "100", "macro": "{$ONLY_FIRST}", "value": "a"},
            {"hostid": "200", "macro": "{$ONLY_SECOND}", "value": "b"},
        ],
    )

    facts = ZabbixMonitoringSource(zapi=zapi).fetch_hosts(HostQuery())

    by_id = {f.host_id: f.macros for f in facts}
    assert by_id["10"] == {"{$ONLY_FIRST}": "a"}
    assert by_id["20"] == {"{$ONLY_SECOND}": "b"}


def test_to_facts_later_template_overrides_earlier_when_same_macro() -> None:
    """Two templates linked to one host with the same macro: later wins
    (matches the parentTemplates iteration order)."""
    zapi = _zapi_returning(
        hosts=[
            _api_host(
                hostid="10",
                parentTemplates=[{"templateid": "100"}, {"templateid": "200"}],
            ),
        ],
        template_macros=[
            {"hostid": "100", "macro": "{$X}", "value": "from-100"},
            {"hostid": "200", "macro": "{$X}", "value": "from-200"},
        ],
    )

    facts = ZabbixMonitoringSource(zapi=zapi).fetch_hosts(HostQuery())

    assert facts[0].macros == {"{$X}": "from-200"}
