import pytest
from zabbix_automap.config.schema import ConnectivityConfig, RouterBlockConfig


def test_connectivity_defaults() -> None:
    conn = ConnectivityConfig(gateway_group="Routers")
    assert conn.localnet_node is True
    assert conn.lan_in_item == "net.if.in[{$LINK_LAN_IF}]"
    assert conn.lan_out_item == "net.if.out[{$LINK_LAN_IF}]"
    assert conn.hypervisor_group == "Hypervisors"


def test_router_block_host_networks_default() -> None:
    block = RouterBlockConfig()
    assert block.host_networks == []


def test_router_block_host_networks_set() -> None:
    block = RouterBlockConfig(host_networks=["10.0.1.0/24", "10.0.2.0/24"])
    assert block.host_networks == ["10.0.1.0/24", "10.0.2.0/24"]
