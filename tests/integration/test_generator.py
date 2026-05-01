# tests/integration/test_generator.py
from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from zabbix_utils import ZabbixAPI

from zabbix_automap.config.schema import (
    CityConfig,
    GeneratorConfig,
    HypervisorBlockConfig,
    RouterBlockConfig,
    ServerGroupConfig,
)
from zabbix_automap.generator.cleanup import cleanup_generated
from zabbix_automap.generator.factory import ZabbixFactory
from zabbix_automap.generator.metadata import HostMetadataGenerator
from zabbix_automap.generator.presets.custom import CustomPresetBuilder
from zabbix_automap.generator.presets.flat import FlatPreset
from zabbix_automap.generator.presets.network import NetworkPresetBuilder

TAG = "test-automap-generated"


@pytest.fixture(autouse=True)
def cleanup_after(zapi: ZabbixAPI) -> Generator[None, None, None]:
    yield
    cleanup_generated(zapi, TAG, "test-automap")


def test_flat_preset_creates_hosts(zapi: ZabbixAPI) -> None:
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=42)
    preset = FlatPreset(factory, gen)
    hostids = preset.generate(5, TAG)
    assert len(hostids) == 5

    hosts: list[dict[str, str]] = zapi.host.get(
        tags=[{"tag": TAG, "value": "true", "operator": 0}],
        output=["hostid"],
    )
    assert len(hosts) == 5


def test_cleanup_removes_hosts(zapi: ZabbixAPI) -> None:
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=1)
    FlatPreset(factory, gen).generate(3, TAG)

    cleanup_generated(zapi, TAG, "test-automap")

    hosts: list[dict[str, str]] = zapi.host.get(
        tags=[{"tag": TAG, "value": "true", "operator": 0}],
        output=["hostid"],
    )
    assert len(hosts) == 0


def test_network_preset_creates_hosts_with_all_four_types(zapi: ZabbixAPI) -> None:
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=42)
    preset = NetworkPresetBuilder(factory, gen)
    hostids = preset.generate(30, TAG)

    assert len(hostids) > 0

    hosts: list[dict[str, Any]] = zapi.host.get(
        tags=[{"tag": TAG, "value": "true", "operator": 0}],
        output=["hostid"],
        selectInventory=["type", "tag", "host_networks"],
    )
    types = {h["inventory"]["type"] for h in hosts}
    assert "router" in types
    assert "hypervisor" in types
    assert "vm" in types
    assert "server" in types


def test_network_preset_router_has_peer_macro(zapi: ZabbixAPI) -> None:
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=42)
    NetworkPresetBuilder(factory, gen).generate(20, TAG)

    routers: list[dict[str, Any]] = zapi.host.get(
        tags=[{"tag": TAG, "value": "true", "operator": 0}],
        output=["hostid", "host"],
        selectInventory=["type"],
        selectMacros=["macro", "value"],
    )
    router_hosts = [h for h in routers if h["inventory"]["type"] == "router"]
    assert len(router_hosts) == 3  # one per city

    for router in router_hosts:
        peer_macros = [m for m in router["macros"] if m["macro"] == "{$AUTOMAP_PEER}"]
        assert len(peer_macros) == 1, f"Router {router['host']} missing peer macro"
        assert peer_macros[0]["value"] != "", f"Router {router['host']} has empty peer"


def test_network_preset_vms_have_hypervisor_tag(zapi: ZabbixAPI) -> None:
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=42)
    NetworkPresetBuilder(factory, gen).generate(20, TAG)

    hosts: list[dict[str, Any]] = zapi.host.get(
        tags=[{"tag": TAG, "value": "true", "operator": 0}],
        output=["hostid"],
        selectInventory=["type", "tag"],
    )
    vms = [h for h in hosts if h["inventory"]["type"] == "vm"]
    assert len(vms) > 0
    for vm in vms:
        assert vm["inventory"]["tag"] != "", f"VM {vm['hostid']} has empty tag"


def test_custom_preset_creates_correct_topology(zapi: ZabbixAPI) -> None:
    topology = [
        CityConfig(
            location="Russia",
            city="SPb",
            blocks=[
                RouterBlockConfig(peer_cities=["Frankfurt"]),
                ServerGroupConfig(count=2),
                HypervisorBlockConfig(mode="small", vms_per_subnet=2),
            ],
        ),
        CityConfig(
            location="Germany",
            city="Frankfurt",
            blocks=[
                RouterBlockConfig(peer_cities=["SPb"]),
                HypervisorBlockConfig(mode="large", vms_per_subnet=2),
            ],
        ),
    ]
    cfg = GeneratorConfig(preset="custom", topology=topology, seed=7)
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=7)

    preset = CustomPresetBuilder(factory, gen, cfg)
    hostids = preset.generate(0, TAG)

    hosts: list[dict[str, Any]] = zapi.host.get(
        tags=[{"tag": TAG, "value": "true", "operator": 0}],
        output=["hostid"],
        selectInventory=["location", "site_city"],
    )
    returned_ids = {h["hostid"] for h in hosts}
    assert returned_ids == set(hostids)

    locations = {h["inventory"]["location"] for h in hosts}
    assert locations == {"Russia", "Germany"}

    cities = {h["inventory"]["site_city"] for h in hosts}
    assert cities == {"SPb", "Frankfurt"}
