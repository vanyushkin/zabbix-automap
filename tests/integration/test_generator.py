"""Integration tests for the new TopologyGenerator + ZabbixHostWriter."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from zabbix_utils import ZabbixAPI

from zabbix_automap.cleanup.automap_cleanup import run_cleanup
from zabbix_automap.config.topology_spec import CitySpec, ClientSpec, TopologySpec
from zabbix_automap.contracts import (
    HypervisorClusterPrimitive,
    RouterPrimitive,
    ServerGroupPrimitive,
)
from zabbix_automap.generator.orchestrator import TopologyGenerator
from zabbix_automap.generator.zabbix_host_writer import ZabbixHostWriter
from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

TAG = "test-generator-generated"
_MARKER = "[automap-managed-test]"


@pytest.fixture(autouse=True)
def cleanup_after(zapi: ZabbixAPI) -> Generator[None, None, None]:
    yield
    renderer = ZabbixSysmapRenderer(
        zapi=zapi,
        automap_name_prefix="test-automap-",
        automap_description_marker=_MARKER,
    )
    run_cleanup(
        zapi,
        renderer,
        map_marker=_MARKER,
        host_tag_key=TAG,
        host_tag_value_prefix="true",
    )


def _generate(zapi: ZabbixAPI, spec: TopologySpec) -> int:
    writer = ZabbixHostWriter(zapi=zapi)
    return len(TopologyGenerator(writer=writer, tag_prefix=TAG).generate(spec))


def test_cleanup_removes_hosts(zapi: ZabbixAPI) -> None:
    spec = TopologySpec(
        clients=[
            ClientSpec(
                name="t",
                cities=[
                    CitySpec(
                        location="Test",
                        city="Site",
                        blocks=[ServerGroupPrimitive(count=3)],
                    )
                ],
            )
        ]
    )
    _generate(zapi, spec)

    renderer = ZabbixSysmapRenderer(
        zapi=zapi,
        automap_name_prefix="test-automap-",
        automap_description_marker=_MARKER,
    )
    run_cleanup(
        zapi,
        renderer,
        map_marker=_MARKER,
        host_tag_key=TAG,
        host_tag_value_prefix="true",
    )

    hosts: list[dict[str, str]] = zapi.host.get(
        tags=[{"tag": TAG, "value": "true", "operator": 0}],
        output=["hostid"],
    )
    assert len(hosts) == 0


def test_topology_generator_creates_correct_topology(zapi: ZabbixAPI) -> None:
    spec = TopologySpec(
        clients=[
            ClientSpec(
                name="t",
                cities=[
                    CitySpec(
                        location="Russia",
                        city="SPb",
                        blocks=[
                            RouterPrimitive(peer_cities=["Frankfurt"]),
                            ServerGroupPrimitive(count=2),
                            HypervisorClusterPrimitive(mode="small", vms_per_subnet=2),
                        ],
                    ),
                    CitySpec(
                        location="Germany",
                        city="Frankfurt",
                        blocks=[
                            RouterPrimitive(peer_cities=["SPb"]),
                            HypervisorClusterPrimitive(mode="large", vms_per_subnet=2),
                        ],
                    ),
                ],
            )
        ]
    )
    created_count = _generate(zapi, spec)
    assert created_count > 0

    hosts: list[dict[str, Any]] = zapi.host.get(
        tags=[{"tag": TAG, "value": "true", "operator": 0}],
        output=["hostid"],
        selectInventory=["location", "site_city"],
    )
    locations = {h["inventory"]["location"] for h in hosts}
    assert locations == {"Russia", "Germany"}

    cities = {h["inventory"]["site_city"] for h in hosts}
    assert cities == {"SPb", "Frankfurt"}


def test_topology_generator_router_has_peer_macro(zapi: ZabbixAPI) -> None:
    spec = TopologySpec(
        clients=[
            ClientSpec(
                name="t",
                cities=[
                    CitySpec(
                        location="Russia",
                        city="Moscow",
                        blocks=[RouterPrimitive(peer_cities=["SPb"])],
                    ),
                    CitySpec(
                        location="Russia",
                        city="SPb",
                        blocks=[RouterPrimitive(peer_cities=["Moscow"])],
                    ),
                ],
            )
        ]
    )
    _generate(zapi, spec)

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
