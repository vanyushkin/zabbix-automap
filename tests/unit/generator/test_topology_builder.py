from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from zabbix_automap.config.schema import (
    CityConfig,
    HypervisorBlockConfig,
    RouterBlockConfig,
    ServerGroupConfig,
)
from zabbix_automap.generator.factory import ZabbixFactory
from zabbix_automap.generator.metadata import HostMetadataGenerator
from zabbix_automap.generator.presets.topology import TopologyBuilder


def _factory() -> MagicMock:
    f = MagicMock(spec=ZabbixFactory)
    f.ensure_group.return_value = "grp-1"
    f.create_host.side_effect = lambda **_kw: _kw["hostname"]
    f.zapi = MagicMock()
    f.zapi.template.get.return_value = []
    return f


def _gen() -> HostMetadataGenerator:
    return HostMetadataGenerator(seed=42)


def _two_city_topology() -> list[CityConfig]:
    return [
        CityConfig(
            location="Russia",
            city="SPb",
            blocks=[
                RouterBlockConfig(peer_cities=["Frankfurt"]),
                ServerGroupConfig(count=1),
            ],
        ),
        CityConfig(
            location="Germany",
            city="Frankfurt",
            blocks=[RouterBlockConfig()],
        ),
    ]


def test_router_peer_macro_resolved(monkeypatch: pytest.MonkeyPatch) -> None:
    topology = _two_city_topology()
    factory = _factory()

    from zabbix_automap.generator.metrics import template_manager as tm_mod

    monkeypatch.setattr(tm_mod.TemplateManager, "ensure_templates", lambda self: {})

    builder = TopologyBuilder(factory, _gen(), topology)
    builder.generate("demo-tag")

    # SPb router should point at Frankfurt's primary router
    spb_router_call: Any = next(
        c for c in factory.create_host.call_args_list if c.kwargs["hostname"] == "router-spb-00"
    )
    assert spb_router_call.kwargs["macros"]["{$AUTOMAP_PEER}"] == "router-fra-00"


def test_transit_router_has_no_peer_macro(monkeypatch: pytest.MonkeyPatch) -> None:
    topology = _two_city_topology()
    factory = _factory()

    from zabbix_automap.generator.metrics import template_manager as tm_mod

    monkeypatch.setattr(tm_mod.TemplateManager, "ensure_templates", lambda self: {})

    builder = TopologyBuilder(factory, _gen(), topology)
    builder.generate("demo-tag")

    fra_router_call: Any = next(
        c for c in factory.create_host.call_args_list if c.kwargs["hostname"] == "router-fra-00"
    )
    assert "{$AUTOMAP_PEER}" not in fra_router_call.kwargs["macros"]


def test_multi_uplink_router_gets_two_macros(monkeypatch: pytest.MonkeyPatch) -> None:
    topology = [
        CityConfig(
            location="Germany",
            city="Frankfurt",
            blocks=[RouterBlockConfig(peer_cities=["SPb", "VPN-Hub"])],
        ),
        CityConfig(location="Russia", city="SPb", blocks=[RouterBlockConfig()]),
        CityConfig(location="Transit", city="VPN-Hub", blocks=[RouterBlockConfig()]),
    ]
    factory = _factory()

    from zabbix_automap.generator.metrics import template_manager as tm_mod

    monkeypatch.setattr(tm_mod.TemplateManager, "ensure_templates", lambda self: {})

    builder = TopologyBuilder(factory, _gen(), topology)
    builder.generate("tag")

    fra_call: Any = next(
        c for c in factory.create_host.call_args_list if c.kwargs["hostname"] == "router-fra-00"
    )
    assert fra_call.kwargs["macros"]["{$AUTOMAP_PEER}"] == "router-spb-00"
    assert fra_call.kwargs["macros"]["{$AUTOMAP_PEER_2}"] == "router-vpn-00"


def test_hypervisor_cluster_block_creates_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    topology = [
        CityConfig(
            location="Russia",
            city="SPb",
            blocks=[
                RouterBlockConfig(),
                HypervisorBlockConfig(mode="small", vms_per_subnet=2, subnet_count=1),
            ],
        ),
    ]
    factory = _factory()

    from zabbix_automap.generator.metrics import template_manager as tm_mod

    monkeypatch.setattr(tm_mod.TemplateManager, "ensure_templates", lambda self: {})

    builder = TopologyBuilder(factory, _gen(), topology)
    hostids = builder.generate("tag")
    # 1 router + HypervisorCluster(small, subnet_count=1, vms_per_subnet=2):
    # small mode = 1 hypervisor + 2 VMs per subnet * 1 subnet = 3 hosts
    # total: 1 + 3 = 4
    assert len(hostids) == 4


def test_topology_creates_expected_host_count(monkeypatch: pytest.MonkeyPatch) -> None:
    topology = _two_city_topology()
    factory = _factory()

    from zabbix_automap.generator.metrics import template_manager as tm_mod

    monkeypatch.setattr(
        tm_mod.TemplateManager, "ensure_templates", lambda self: {"linux": "100", "windows": "101"}
    )

    builder = TopologyBuilder(factory, _gen(), topology)
    hostids = builder.generate("demo-tag")
    # SPb: 1 router + 1 server; Frankfurt: 1 router = 3 total
    assert len(hostids) == 3


def test_snmp_router_inventory_os_is_network_device(monkeypatch: pytest.MonkeyPatch) -> None:
    topology = [
        CityConfig(
            location="Russia",
            city="Moscow",
            blocks=[RouterBlockConfig(os_type="snmp")],
        ),
    ]
    factory = _factory()
    from zabbix_automap.generator.metrics import template_manager as tm_mod

    monkeypatch.setattr(tm_mod.TemplateManager, "ensure_templates", lambda self: {})
    TopologyBuilder(factory, _gen(), topology).generate("tag")
    call: Any = next(
        c for c in factory.create_host.call_args_list if c.kwargs["hostname"] == "router-mos-00"
    )
    assert call.kwargs["inventory"]["os"] == "Network Device"


def test_linux_router_inventory_os_is_linux(monkeypatch: pytest.MonkeyPatch) -> None:
    topology = [
        CityConfig(
            location="Russia",
            city="Moscow",
            blocks=[RouterBlockConfig()],  # default os_type="linux"
        ),
    ]
    factory = _factory()
    from zabbix_automap.generator.metrics import template_manager as tm_mod

    monkeypatch.setattr(tm_mod.TemplateManager, "ensure_templates", lambda self: {})
    TopologyBuilder(factory, _gen(), topology).generate("tag")
    call: Any = next(
        c for c in factory.create_host.call_args_list if c.kwargs["hostname"] == "router-mos-00"
    )
    assert call.kwargs["inventory"]["os"] == "Linux"


def test_snmp_router_uses_snmp_template_id(monkeypatch: pytest.MonkeyPatch) -> None:
    topology = [
        CityConfig(
            location="Russia",
            city="Moscow",
            blocks=[RouterBlockConfig(os_type="snmp")],
        ),
    ]
    factory = _factory()
    from zabbix_automap.generator.metrics import template_manager as tm_mod

    monkeypatch.setattr(
        tm_mod.TemplateManager,
        "ensure_templates",
        lambda self: {"linux": "100", "windows": "101", "snmp": "999"},
    )
    TopologyBuilder(factory, _gen(), topology).generate("tag")
    call: Any = next(
        c for c in factory.create_host.call_args_list if c.kwargs["hostname"] == "router-mos-00"
    )
    assert call.kwargs["template_ids"] == ["999"]
