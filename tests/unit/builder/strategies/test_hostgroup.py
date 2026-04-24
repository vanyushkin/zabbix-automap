# tests/unit/builder/strategies/test_hostgroup.py
from tests.conftest import make_host
from zabbix_automap.builder.strategies.hostgroup import HostGroupStrategy
from zabbix_automap.config.schema import GroupingConfig


def _cfg() -> GroupingConfig:
    return GroupingConfig(strategy="hostgroup", fallback_label="Unknown")


def test_slash_group_splits_into_path() -> None:
    strategy = HostGroupStrategy(_cfg())
    host = make_host(groups=["DC/Moscow/VLAN100"])
    assert strategy.get_path(host) == ["DC", "Moscow", "VLAN100"]


def test_first_slash_group_wins() -> None:
    strategy = HostGroupStrategy(_cfg())
    host = make_host(groups=["Linux servers", "DC/Moscow/VLAN100"])
    assert strategy.get_path(host) == ["DC", "Moscow", "VLAN100"]


def test_no_slash_group_returns_single_element() -> None:
    strategy = HostGroupStrategy(_cfg())
    host = make_host(groups=["Servers"])
    assert strategy.get_path(host) == ["Servers"]


def test_no_groups_falls_back() -> None:
    strategy = HostGroupStrategy(_cfg())
    host = make_host(groups=[])
    assert strategy.get_path(host) == ["Unknown"]
