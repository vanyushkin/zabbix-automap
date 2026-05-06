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
    mock_api.item.get.return_value = [{"itemid": "55001", "key_": "net.if.in[eth0]"}]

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
