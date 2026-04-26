from __future__ import annotations

import ipaddress
from unittest.mock import MagicMock

from zabbix_automap.generator.metadata import HostMetadataGenerator
from zabbix_automap.generator.topology.ip_pool import IpPool
from zabbix_automap.generator.topology.router import RouterNode
from zabbix_automap.generator.topology.server_group import ServerGroup


def _make_factory(hostid: str = "999") -> MagicMock:
    factory = MagicMock()
    factory.ensure_group.return_value = "grp-1"
    factory.create_host.return_value = hostid
    return factory


def _make_gen() -> HostMetadataGenerator:
    return HostMetadataGenerator(seed=42)


def _make_pool() -> IpPool:
    return IpPool(seed=0)


class TestRouterNode:
    def test_returns_one_hostid(self) -> None:
        factory = _make_factory("42")
        node = RouterNode()
        result = node.generate(factory, "Russia", "Moscow", _make_pool(), "test-tag", _make_gen())
        assert result == ["42"]

    def test_creates_host_in_routers_group(self) -> None:
        factory = _make_factory()
        RouterNode().generate(factory, "Russia", "Moscow", _make_pool(), "test-tag", _make_gen())
        factory.ensure_group.assert_called_once_with("Routers")

    def test_inventory_type_is_router(self) -> None:
        factory = _make_factory()
        RouterNode().generate(factory, "Russia", "Moscow", _make_pool(), "test-tag", _make_gen())
        _, kwargs = factory.create_host.call_args
        assert kwargs["inventory"]["type"] == "router"

    def test_inventory_tag_is_empty(self) -> None:
        factory = _make_factory()
        RouterNode().generate(factory, "Russia", "Moscow", _make_pool(), "test-tag", _make_gen())
        _, kwargs = factory.create_host.call_args
        assert kwargs["inventory"]["tag"] == ""

    def test_ip_is_public_rfc5737(self) -> None:
        factory = _make_factory()
        RouterNode().generate(factory, "Russia", "Moscow", _make_pool(), "test-tag", _make_gen())
        _, kwargs = factory.create_host.call_args
        addr = ipaddress.IPv4Address(kwargs["ip"])
        rfc = [
            ipaddress.IPv4Network("203.0.113.0/24"),
            ipaddress.IPv4Network("198.51.100.0/24"),
            ipaddress.IPv4Network("192.0.2.0/24"),
        ]
        assert any(addr in net for net in rfc)

    def test_peer_macro_set_when_peer_name_given(self) -> None:
        factory = _make_factory()
        RouterNode(peer_name="router-fra-00").generate(
            factory, "Russia", "Moscow", _make_pool(), "test-tag", _make_gen()
        )
        _, kwargs = factory.create_host.call_args
        assert kwargs["macros"]["{$AUTOMAP_PEER}"] == "router-fra-00"

    def test_no_peer_macro_when_peer_name_none(self) -> None:
        factory = _make_factory()
        RouterNode(peer_name=None).generate(
            factory, "Russia", "Moscow", _make_pool(), "test-tag", _make_gen()
        )
        _, kwargs = factory.create_host.call_args
        assert "{$AUTOMAP_PEER}" not in kwargs["macros"]

    def test_hostname_format(self) -> None:
        factory = _make_factory()
        RouterNode().generate(factory, "Russia", "Moscow", _make_pool(), "test-tag", _make_gen())
        _, kwargs = factory.create_host.call_args
        assert kwargs["hostname"] == "router-mos-00"

    def test_tag_prefix_passed_through(self) -> None:
        factory = _make_factory()
        RouterNode().generate(factory, "Russia", "Moscow", _make_pool(), "my-tag", _make_gen())
        _, kwargs = factory.create_host.call_args
        assert kwargs["tag_prefix"] == "my-tag"


class TestServerGroup:
    def test_returns_correct_count(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(3)]
        result = ServerGroup(count=3).generate(
            factory, "Russia", "Moscow", _make_pool(), "test-tag", _make_gen()
        )
        assert len(result) == 3

    def test_creates_hosts_in_servers_group(self) -> None:
        factory = _make_factory()
        ServerGroup(count=2).generate(
            factory, "Russia", "Moscow", _make_pool(), "test-tag", _make_gen()
        )
        factory.ensure_group.assert_any_call("Servers")

    def test_inventory_type_is_server(self) -> None:
        factory = _make_factory()
        ServerGroup(count=1).generate(
            factory, "Russia", "Moscow", _make_pool(), "test-tag", _make_gen()
        )
        _, kwargs = factory.create_host.call_args
        assert kwargs["inventory"]["type"] == "server"

    def test_inventory_tag_is_empty(self) -> None:
        factory = _make_factory()
        ServerGroup(count=1).generate(
            factory, "Russia", "Moscow", _make_pool(), "test-tag", _make_gen()
        )
        _, kwargs = factory.create_host.call_args
        assert kwargs["inventory"]["tag"] == ""

    def test_ip_is_private(self) -> None:
        import ipaddress
        factory = _make_factory()
        ServerGroup(count=1).generate(
            factory, "Russia", "Moscow", _make_pool(), "test-tag", _make_gen()
        )
        _, kwargs = factory.create_host.call_args
        addr = ipaddress.IPv4Address(kwargs["ip"])
        assert addr.is_private

    def test_all_servers_share_one_subnet(self) -> None:
        import ipaddress
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(3)]
        pool = _make_pool()
        ServerGroup(count=3).generate(factory, "Russia", "Moscow", pool, "test-tag", _make_gen())
        calls = factory.create_host.call_args_list
        ips = [ipaddress.IPv4Address(c.kwargs["ip"]) for c in calls]
        networks = {ipaddress.IPv4Network(f"{ip}/24", strict=False) for ip in ips}
        assert len(networks) == 1

    def test_hostname_prefix_contains_city(self) -> None:
        factory = _make_factory()
        ServerGroup(count=1).generate(
            factory, "Russia", "Moscow", _make_pool(), "test-tag", _make_gen()
        )
        _, kwargs = factory.create_host.call_args
        assert "mos" in kwargs["hostname"]
