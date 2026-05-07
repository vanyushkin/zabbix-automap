from __future__ import annotations

import ipaddress
import ipaddress as _ipaddress
from typing import Any
from unittest.mock import MagicMock

from zabbix_automap.generator.metadata import HostMetadataGenerator
from zabbix_automap.generator.topology.base import GenerateContext
from zabbix_automap.generator.topology.hypervisor_cluster import HypervisorCluster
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


def _ctx(
    factory: Any,
    *,
    city: str = "Moscow",
    tag: str = "t",
    ip_pool: IpPool | None = None,
    template_ids: dict[str, str] | None = None,
) -> GenerateContext:
    return GenerateContext(
        factory=factory,
        location="Russia",
        city=city,
        ip_pool=ip_pool or _make_pool(),
        tag=tag,
        gen=_make_gen(),
        template_ids=template_ids or {},
    )


class TestRouterNode:
    def test_returns_one_hostid(self) -> None:
        factory = _make_factory("42")
        result = RouterNode().generate(_ctx(factory))
        assert result == ["42"]

    def test_creates_host_in_routers_group(self) -> None:
        factory = _make_factory()
        RouterNode().generate(_ctx(factory))
        factory.ensure_group.assert_called_once_with("Routers")

    def test_inventory_type_is_router(self) -> None:
        factory = _make_factory()
        RouterNode().generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["inventory"]["type"] == "router"

    def test_inventory_tag_is_empty(self) -> None:
        factory = _make_factory()
        RouterNode().generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["inventory"]["tag"] == ""

    def test_ip_is_public_rfc5737(self) -> None:
        factory = _make_factory()
        RouterNode().generate(_ctx(factory))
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
        RouterNode(peer_names=["router-fra-00"]).generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["macros"]["{$AUTOMAP_PEER}"] == "router-fra-00"

    def test_no_peer_macro_when_peer_names_empty(self) -> None:
        factory = _make_factory()
        RouterNode().generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert "{$AUTOMAP_PEER}" not in kwargs["macros"]

    def test_multi_peer_macros(self) -> None:
        factory = _make_factory()
        RouterNode(peer_names=["router-fra-00", "router-hub-00"]).generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["macros"]["{$AUTOMAP_PEER}"] == "router-fra-00"
        assert kwargs["macros"]["{$AUTOMAP_PEER_2}"] == "router-hub-00"

    def test_hostname_index_zero(self) -> None:
        factory = _make_factory()
        RouterNode().generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["hostname"] == "router-mos-00"

    def test_hostname_index_nonzero(self) -> None:
        factory = _make_factory()
        RouterNode(index=1).generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["hostname"] == "router-mos-01"

    def test_tag_prefix_passed_through(self) -> None:
        factory = _make_factory()
        RouterNode().generate(_ctx(factory, tag="my-tag"))
        _, kwargs = factory.create_host.call_args
        assert kwargs["tag_prefix"] == "my-tag"

    def test_visible_name_equals_hostname(self) -> None:
        factory = _make_factory()
        RouterNode(index=1).generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["visible_name"] == kwargs["hostname"]


class TestServerGroup:
    def test_returns_correct_count(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(3)]
        result = ServerGroup(count=3).generate(_ctx(factory))
        assert len(result) == 3

    def test_creates_hosts_in_servers_group(self) -> None:
        factory = _make_factory()
        ServerGroup(count=2).generate(_ctx(factory))
        factory.ensure_group.assert_any_call("Servers")

    def test_inventory_type_is_server(self) -> None:
        factory = _make_factory()
        ServerGroup(count=1).generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["inventory"]["type"] == "server"

    def test_inventory_tag_is_empty(self) -> None:
        factory = _make_factory()
        ServerGroup(count=1).generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["inventory"]["tag"] == ""

    def test_ip_is_private(self) -> None:
        import ipaddress

        factory = _make_factory()
        ServerGroup(count=1).generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        addr = ipaddress.IPv4Address(kwargs["ip"])
        assert addr.is_private

    def test_all_servers_share_one_subnet(self) -> None:
        import ipaddress

        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(3)]
        pool = _make_pool()
        ServerGroup(count=3).generate(_ctx(factory, ip_pool=pool))
        calls = factory.create_host.call_args_list
        ips = [ipaddress.IPv4Address(c.kwargs["ip"]) for c in calls]
        networks = {ipaddress.IPv4Network(f"{ip}/24", strict=False) for ip in ips}
        assert len(networks) == 1

    def test_hostname_contains_city_prefix(self) -> None:
        factory = _make_factory()
        ServerGroup(count=1).generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert "mos" in kwargs["hostname"]


_RFC5737 = [
    _ipaddress.IPv4Network("203.0.113.0/24"),
    _ipaddress.IPv4Network("198.51.100.0/24"),
    _ipaddress.IPv4Network("192.0.2.0/24"),
]


def _is_public(ip: str) -> bool:
    addr = _ipaddress.IPv4Address(ip)
    return any(addr in net for net in _RFC5737)


def _is_private(ip: str) -> bool:
    return _ipaddress.IPv4Address(ip).is_private


class TestHypervisorClusterSmall:
    def test_creates_one_hypervisor_plus_vms(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(10)]
        cluster = HypervisorCluster(mode="small", vms_per_subnet=3)
        result = cluster.generate(_ctx(factory))
        # 1 hypervisor + 3 VMs = 4 hosts
        assert len(result) == 4

    def test_hypervisor_has_public_ip(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(10)]
        HypervisorCluster(mode="small", vms_per_subnet=2).generate(_ctx(factory))
        first_call_kwargs = factory.create_host.call_args_list[0].kwargs
        assert _is_public(first_call_kwargs["ip"])

    def test_hypervisor_type_in_inventory(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(10)]
        HypervisorCluster(mode="small", vms_per_subnet=2).generate(_ctx(factory))
        first_call_kwargs = factory.create_host.call_args_list[0].kwargs
        assert first_call_kwargs["inventory"]["type"] == "hypervisor"

    def test_hypervisor_tag_is_empty(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(10)]
        HypervisorCluster(mode="small", vms_per_subnet=2).generate(_ctx(factory))
        first_call_kwargs = factory.create_host.call_args_list[0].kwargs
        assert first_call_kwargs["inventory"]["tag"] == ""

    def test_vms_type_is_vm(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(10)]
        HypervisorCluster(mode="small", vms_per_subnet=3).generate(_ctx(factory))
        vm_calls = factory.create_host.call_args_list[1:]
        for c in vm_calls:
            assert c.kwargs["inventory"]["type"] == "vm"

    def test_vm_tag_is_hypervisor_hostname(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(10)]
        HypervisorCluster(mode="small", vms_per_subnet=3).generate(_ctx(factory))
        hyp_hostname = factory.create_host.call_args_list[0].kwargs["hostname"]
        vm_calls = factory.create_host.call_args_list[1:]
        for c in vm_calls:
            assert c.kwargs["inventory"]["tag"] == hyp_hostname

    def test_all_vms_have_private_ip(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(20)]
        HypervisorCluster(mode="small", vms_per_subnet=5).generate(_ctx(factory))
        vm_calls = factory.create_host.call_args_list[1:]
        vm_ips = [c.kwargs["ip"] for c in vm_calls]
        assert all(_is_private(ip) for ip in vm_ips)

    def test_hypervisor_hostname_contains_hyp(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(10)]
        HypervisorCluster(mode="small", vms_per_subnet=2).generate(_ctx(factory))
        hyp_hostname = factory.create_host.call_args_list[0].kwargs["hostname"]
        assert "hyp" in hyp_hostname


class TestHypervisorClusterLarge:
    def test_creates_two_hypervisors_plus_vms(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(20)]
        cluster = HypervisorCluster(mode="large", vms_per_subnet=4)
        result = cluster.generate(_ctx(factory))
        # 2 hypervisors + 4 VMs = 6 hosts
        assert len(result) == 6

    def test_vms_split_between_hypervisors(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(20)]
        HypervisorCluster(mode="large", vms_per_subnet=4).generate(_ctx(factory))
        hyp_names = {
            factory.create_host.call_args_list[0].kwargs["hostname"],
            factory.create_host.call_args_list[1].kwargs["hostname"],
        }
        vm_tags = {c.kwargs["inventory"]["tag"] for c in factory.create_host.call_args_list[2:]}
        assert vm_tags == hyp_names


class TestHypervisorClusterShared:
    def test_creates_one_hypervisor_plus_vms_across_subnets(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(50)]
        cluster = HypervisorCluster(mode="shared", vms_per_subnet=3, subnet_count=5)
        result = cluster.generate(_ctx(factory))
        # 1 hypervisor + 5 subnets × 3 VMs = 16 hosts
        assert len(result) == 16

    def test_vm_tags_include_subnet_index(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(50)]
        HypervisorCluster(mode="shared", vms_per_subnet=2, subnet_count=3).generate(_ctx(factory))
        vm_calls = factory.create_host.call_args_list[1:]
        tags = {c.kwargs["inventory"]["tag"] for c in vm_calls}
        # Tags should be like "hyp-mos-00/0", "hyp-mos-00/1", "hyp-mos-00/2"
        assert all("/" in t for t in tags)

    def test_hypervisor_host_networks_lists_all_subnets(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(50)]
        HypervisorCluster(mode="shared", vms_per_subnet=2, subnet_count=3).generate(_ctx(factory))
        hyp_kwargs = factory.create_host.call_args_list[0].kwargs
        host_networks = hyp_kwargs["inventory"]["host_networks"]
        # comma-separated CIDRs
        parts = host_networks.split(",")
        assert len(parts) == 3


class TestTemplateIdsPropagation:
    def test_router_passes_template_id_when_context_has_it(self) -> None:
        factory = _make_factory()
        factory.create_host.return_value = "1"
        ctx = _ctx(factory, template_ids={"linux": "tpl-1", "windows": "tpl-2"})
        RouterNode().generate(ctx)
        _, kwargs = factory.create_host.call_args
        assert kwargs["template_ids"] in (["tpl-1"], ["tpl-2"])

    def test_router_passes_no_template_id_when_context_empty(self) -> None:
        factory = _make_factory()
        factory.create_host.return_value = "1"
        RouterNode().generate(_ctx(factory))  # template_ids={}
        _, kwargs = factory.create_host.call_args
        assert kwargs["template_ids"] == []

    def test_server_group_inventory_has_os_field(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = ["1", "2"]
        ServerGroup(count=1).generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["inventory"]["os"] in ("Linux", "Windows")

    def test_hypervisor_inventory_has_os_field(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(10)]
        HypervisorCluster(mode="small", vms_per_subnet=2).generate(_ctx(factory))
        for call in factory.create_host.call_args_list:
            assert call.kwargs["inventory"]["os"] in ("Linux", "Windows")


class TestRouterNodeMacros:
    def test_link_if_macro_set_for_snmp(self) -> None:
        factory = _make_factory()
        RouterNode(os_type="snmp").generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["macros"]["{$LINK_IF}"] == "ether1"

    def test_link_if_macro_set_for_linux(self) -> None:
        factory = _make_factory()
        RouterNode(os_type="linux").generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["macros"]["{$LINK_IF}"] == "eth0"

    def test_link_lan_if_macro_set_for_snmp(self) -> None:
        factory = _make_factory()
        RouterNode(os_type="snmp").generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["macros"]["{$LINK_LAN_IF}"] == "ether2"

    def test_link_lan_if_macro_set_for_linux(self) -> None:
        factory = _make_factory()
        RouterNode(os_type="linux").generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["macros"]["{$LINK_LAN_IF}"] == "eth1"

    def test_host_networks_written_to_inventory(self) -> None:
        factory = _make_factory()
        RouterNode(host_networks=["10.0.1.0/24", "10.0.2.0/24"]).generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["inventory"]["host_networks"] == "10.0.1.0/24,10.0.2.0/24"

    def test_host_networks_empty_by_default(self) -> None:
        factory = _make_factory()
        RouterNode().generate(_ctx(factory))
        _, kwargs = factory.create_host.call_args
        assert kwargs["inventory"]["host_networks"] == ""


class TestHypervisorClusterInternetFacing:
    def test_exactly_one_vm_is_internet_facing_small(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(20)]
        HypervisorCluster(mode="small", vms_per_subnet=5).generate(_ctx(factory))
        vm_calls = factory.create_host.call_args_list[1:]
        internet_facing = [
            c.kwargs["inventory"].get("deployment_status") == "internet_facing" for c in vm_calls
        ]
        assert sum(internet_facing) == 1

    def test_all_vms_have_subnet_tag_small(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(20)]
        HypervisorCluster(mode="small", vms_per_subnet=4).generate(_ctx(factory))
        vm_calls = factory.create_host.call_args_list[1:]
        for c in vm_calls:
            assert "alias" in c.kwargs["inventory"]

    def test_exactly_one_vm_is_internet_facing_shared(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(50)]
        HypervisorCluster(mode="shared", vms_per_subnet=3, subnet_count=4).generate(_ctx(factory))
        vm_calls = factory.create_host.call_args_list[1:]
        internet_facing = [
            c.kwargs["inventory"].get("deployment_status") == "internet_facing" for c in vm_calls
        ]
        assert sum(internet_facing) == 1

    def test_all_vms_have_subnet_tag_shared(self) -> None:
        factory = _make_factory()
        factory.create_host.side_effect = [str(i) for i in range(50)]
        HypervisorCluster(mode="shared", vms_per_subnet=3, subnet_count=4).generate(_ctx(factory))
        vm_calls = factory.create_host.call_args_list[1:]
        for c in vm_calls:
            assert "alias" in c.kwargs["inventory"]


class TestHypervisorClusterMacros:
    def test_hypervisor_has_link_if_macro(self) -> None:
        factory = _make_factory()
        HypervisorCluster(mode="small", vms_per_subnet=1).generate(_ctx(factory))
        calls = factory.create_host.call_args_list
        hyp_call = next(c for c in calls if "hyp-" in c[1]["hostname"])
        assert hyp_call[1]["macros"]["{$LINK_IF}"] == "eth0"

    def test_vm_has_link_if_macro(self) -> None:
        factory = _make_factory()
        HypervisorCluster(mode="small", vms_per_subnet=1).generate(_ctx(factory))
        calls = factory.create_host.call_args_list
        vm_call = next(c for c in calls if "vm-" in c[1]["hostname"])
        assert vm_call[1]["macros"]["{$LINK_IF}"] == "eth0"
