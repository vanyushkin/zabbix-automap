# tests/integration/test_generator.py
from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from zabbix_utils import ZabbixAPI

from zabbix_automap.config.schema import (
    CityConfig,
    HypervisorBlockConfig,
    RouterBlockConfig,
    ServerGroupConfig,
)
from zabbix_automap.generator.cleanup import cleanup_generated
from zabbix_automap.generator.factory import ZabbixFactory
from zabbix_automap.generator.metadata import HostMetadataGenerator
from zabbix_automap.generator.presets.topology import TopologyBuilder

TAG = "test-automap-generated"


@pytest.fixture(autouse=True)
def cleanup_after(zapi: ZabbixAPI) -> Generator[None, None, None]:
    yield
    cleanup_generated(zapi, TAG, "test-automap")


def test_cleanup_removes_hosts(zapi: ZabbixAPI) -> None:
    topology = [
        CityConfig(
            location="Test",
            city="Site",
            blocks=[ServerGroupConfig(count=3)],
        )
    ]
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=1)
    TopologyBuilder(factory, gen, topology).generate(TAG)

    cleanup_generated(zapi, TAG, "test-automap")

    hosts: list[dict[str, str]] = zapi.host.get(
        tags=[{"tag": TAG, "value": "true", "operator": 0}],
        output=["hostid"],
    )
    assert len(hosts) == 0


def test_topology_builder_creates_correct_topology(zapi: ZabbixAPI) -> None:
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
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=7)

    hostids = TopologyBuilder(factory, gen, topology).generate(TAG)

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


def test_topology_builder_router_has_peer_macro(zapi: ZabbixAPI) -> None:
    topology = [
        CityConfig(
            location="Russia",
            city="Moscow",
            blocks=[RouterBlockConfig(peer_cities=["SPb"])],
        ),
        CityConfig(
            location="Russia",
            city="SPb",
            blocks=[RouterBlockConfig(peer_cities=["Moscow"])],
        ),
    ]
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=42)
    TopologyBuilder(factory, gen, topology).generate(TAG)

    routers: list[dict[str, Any]] = zapi.host.get(
        tags=[{"tag": TAG, "value": "true", "operator": 0}],
        output=["hostid", "host"],
        selectInventory=["type"],
        selectMacros=["macro", "value"],
    )
    router_hosts = [h for h in routers if h["inventory"]["type"] == "router"]
    assert len(router_hosts) == 2

    for router in router_hosts:
        peer_macros = [m for m in router["macros"] if m["macro"] == "{$AUTOMAP_PEER}"]
        assert len(peer_macros) == 1, f"Router {router['host']} missing peer macro"
        assert peer_macros[0]["value"] != "", f"Router {router['host']} has empty peer"
