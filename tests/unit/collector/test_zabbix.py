# tests/unit/collector/test_zabbix.py
from unittest.mock import MagicMock, patch

import pytest

from zabbix_automap.collector.zabbix import collect_hosts
from zabbix_automap.config.schema import ConnectivityConfig, ZabbixConfig


def _zabbix_cfg(token: str = "tok") -> ZabbixConfig:
    return ZabbixConfig(url="http://z", api_token=token)


def _conn() -> ConnectivityConfig:
    return ConnectivityConfig(gateway_group="Routers")


def _make_api_host(
    host_id: str = "10001",
    hostname: str = "web-01",
    groups: list[dict[str, str]] | None = None,
    macros: list[dict[str, str]] | None = None,
    inventory: dict[str, str] | None = None,
    ip: str = "10.0.0.1",
) -> dict[str, object]:
    return {
        "hostid": host_id,
        "host": hostname,
        "name": hostname,
        "hostgroups": groups or [{"name": "Linux servers"}],
        "macros": macros or [],
        "inventory": inventory or {},
        "interfaces": [{"ip": ip, "main": "1", "type": "1"}],
    }


@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_returns_raw_hosts(mock_api_cls: MagicMock) -> None:
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = [_make_api_host()]
    mock_api.item.get.return_value = []

    hosts = collect_hosts(_zabbix_cfg(), _conn())

    assert len(hosts) == 1
    assert hosts[0].hostname == "web-01"
    assert hosts[0].is_gateway is False


@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_gateway_detection_by_group(mock_api_cls: MagicMock) -> None:
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = [_make_api_host(groups=[{"name": "Routers"}])]
    mock_api.item.get.side_effect = [
        [{"itemid": "55001", "key_": "net.if.in[eth0]"}],   # link_in
        [{"itemid": "55002", "key_": "net.if.out[eth0]"}],  # link_out
        [],                                                   # lan_in — not found
        [],                                                   # lan_out — not found
    ]

    hosts = collect_hosts(_zabbix_cfg(), _conn())

    assert hosts[0].is_gateway is True
    assert hosts[0].link_in_item_id == "55001"


@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_macros_parsed_correctly(mock_api_cls: MagicMock) -> None:
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = [
        _make_api_host(macros=[{"macro": "{$AUTOMAP_PEER}", "value": "router-fra"}])
    ]
    mock_api.item.get.return_value = []

    hosts = collect_hosts(_zabbix_cfg(), _conn())
    assert hosts[0].macros == {"{$AUTOMAP_PEER}": "router-fra"}


@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_uses_token_auth(mock_api_cls: MagicMock) -> None:
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = []

    collect_hosts(_zabbix_cfg(token="mytoken"), _conn())

    mock_api.login.assert_called_once_with(token="mytoken")


@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_uses_userpass_auth_when_no_token(mock_api_cls: MagicMock) -> None:
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = []
    cfg = ZabbixConfig(url="http://z", user="Admin", password="pass")

    collect_hosts(cfg, _conn())

    mock_api.login.assert_called_once_with(user="Admin", password="pass")


@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_logout_called_on_success(mock_api_cls: MagicMock) -> None:
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = []

    collect_hosts(_zabbix_cfg(), _conn())

    mock_api.logout.assert_called_once()


@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_logout_called_on_exception(mock_api_cls: MagicMock) -> None:
    mock_api = mock_api_cls.return_value
    mock_api.host.get.side_effect = RuntimeError("API error")

    with pytest.raises(RuntimeError):
        collect_hosts(_zabbix_cfg(), _conn())

    mock_api.logout.assert_called_once()


@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_gateway_resolves_four_items(mock_api_cls: MagicMock) -> None:
    """Router (gateway) resolves link_in, link_out, lan_in, lan_out."""
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = [_make_api_host(groups=[{"name": "Routers"}])]
    mock_api.item.get.side_effect = [
        [{"itemid": "101", "key_": "net.if.in[eth0]"}],
        [{"itemid": "102", "key_": "net.if.out[eth0]"}],
        [{"itemid": "103", "key_": "net.if.in[eth1]"}],
        [{"itemid": "104", "key_": "net.if.out[eth1]"}],
    ]

    hosts = collect_hosts(_zabbix_cfg(), _conn())

    assert hosts[0].link_in_item_id == "101"
    assert hosts[0].link_out_item_id == "102"
    assert hosts[0].lan_in_item_id == "103"
    assert hosts[0].lan_out_item_id == "104"


@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_hypervisor_resolves_link_items(mock_api_cls: MagicMock) -> None:
    """Hypervisor resolves link_in/out but not lan items."""
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = [
        _make_api_host(groups=[{"name": "Hypervisors"}])
    ]
    mock_api.item.get.side_effect = [
        [{"itemid": "201", "key_": "net.if.in[eth0]"}],
        [{"itemid": "202", "key_": "net.if.out[eth0]"}],
    ]
    conn = ConnectivityConfig(gateway_group="Routers", hypervisor_group="Hypervisors")

    hosts = collect_hosts(_zabbix_cfg(), conn)

    assert hosts[0].is_hypervisor is True
    assert hosts[0].link_in_item_id == "201"
    assert hosts[0].link_out_item_id == "202"
    assert hosts[0].lan_in_item_id == ""


@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_vm_resolves_link_items(mock_api_cls: MagicMock) -> None:
    """VM resolves link_in/out for localnet cloud link."""
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = [
        _make_api_host(inventory={"type": "vm"})
    ]
    mock_api.item.get.side_effect = [
        [{"itemid": "301", "key_": "net.if.in[eth0]"}],
        [{"itemid": "302", "key_": "net.if.out[eth0]"}],
    ]

    hosts = collect_hosts(_zabbix_cfg(), _conn())

    assert hosts[0].host_type == "vm"
    assert hosts[0].link_in_item_id == "301"
    assert hosts[0].link_out_item_id == "302"


@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_host_networks_parsed_from_inventory(mock_api_cls: MagicMock) -> None:
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = [
        _make_api_host(inventory={"host_networks": "10.0.1.0/24, 10.0.2.0/24"})
    ]
    mock_api.item.get.return_value = []

    hosts = collect_hosts(_zabbix_cfg(), _conn())

    assert hosts[0].host_networks == ["10.0.1.0/24", "10.0.2.0/24"]


@patch("zabbix_automap.collector.zabbix.ZabbixAPI")
def test_plain_server_resolves_no_items(mock_api_cls: MagicMock) -> None:
    """Plain server (not gateway/hypervisor/vm) → zero item.get calls."""
    mock_api = mock_api_cls.return_value
    mock_api.host.get.return_value = [_make_api_host()]
    mock_api.item.get.return_value = []

    collect_hosts(_zabbix_cfg(), _conn())

    mock_api.item.get.assert_not_called()
