# tests/integration/test_pipeline.py
from __future__ import annotations

from collections.abc import Generator

import pytest
from zabbix_utils import ZabbixAPI

from zabbix_automap.builder.graph import build_tree
from zabbix_automap.collector.zabbix import collect_hosts
from zabbix_automap.config.schema import (
    AppConfig,
    CityConfig,
    HypervisorBlockConfig,
    RouterBlockConfig,
    ServerGroupConfig,
)
from zabbix_automap.generator.cleanup import cleanup_generated
from zabbix_automap.generator.factory import ZabbixFactory
from zabbix_automap.generator.metadata import HostMetadataGenerator
from zabbix_automap.generator.metrics.pusher import MetricsPusher
from zabbix_automap.generator.presets.topology import TopologyBuilder
from zabbix_automap.layout.adaptive import AdaptiveLayoutEngine
from zabbix_automap.renderer.zabbix_sysmap import ZabbixSysmapRenderer

TAG = "test-automap-generated"

# 3-city topology used by all pipeline tests
_TOPOLOGY = [
    CityConfig(
        location="Russia",
        city="Moscow",
        blocks=[
            RouterBlockConfig(peer_cities=["SPb"]),
            HypervisorBlockConfig(mode="small", vms_per_subnet=3),
            ServerGroupConfig(count=2),
        ],
    ),
    CityConfig(
        location="Russia",
        city="SPb",
        blocks=[
            RouterBlockConfig(peer_cities=["Frankfurt"]),
            HypervisorBlockConfig(mode="large", vms_per_subnet=3),
        ],
    ),
    CityConfig(
        location="Germany",
        city="Frankfurt",
        blocks=[
            RouterBlockConfig(peer_cities=["Moscow"]),
            HypervisorBlockConfig(mode="shared", vms_per_subnet=3, subnet_count=5),
            ServerGroupConfig(count=2),
        ],
    ),
]


@pytest.fixture(autouse=True)
def cleanup_after(zapi: ZabbixAPI, app_config: AppConfig) -> Generator[None, None, None]:
    yield
    cleanup_generated(zapi, TAG, app_config.map.name_prefix)


def test_full_pipeline_creates_maps(zapi: ZabbixAPI, app_config: AppConfig) -> None:
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=42)
    TopologyBuilder(factory, gen, _TOPOLOGY).generate(TAG)

    hosts = collect_hosts(app_config.zabbix, app_config.connectivity)
    tree = build_tree(hosts, app_config.grouping, app_config.connectivity)
    result = AdaptiveLayoutEngine().compute(tree, app_config.layout, app_config.map)

    renderer = ZabbixSysmapRenderer(zapi=zapi, map_cfg=app_config.map, layout_cfg=app_config.layout)
    renderer.render_global(tree, result)
    renderer.render_hierarchical(tree, result)

    maps: list[dict[str, str]] = zapi.map.get(
        filter={"name": app_config.map.global_map_name}, output=["sysmapid"]
    )
    assert len(maps) == 1


def test_pipeline_idempotent(zapi: ZabbixAPI, app_config: AppConfig) -> None:
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=42)
    TopologyBuilder(factory, gen, _TOPOLOGY).generate(TAG)

    for _ in range(2):
        hosts = collect_hosts(app_config.zabbix, app_config.connectivity)
        tree = build_tree(hosts, app_config.grouping, app_config.connectivity)
        result = AdaptiveLayoutEngine().compute(tree, app_config.layout, app_config.map)
        renderer = ZabbixSysmapRenderer(
            zapi=zapi, map_cfg=app_config.map, layout_cfg=app_config.layout
        )
        renderer.render_global(tree, result)
        renderer.render_hierarchical(tree, result)

    maps: list[dict[str, str]] = zapi.map.get(
        search={"name": app_config.map.name_prefix},
        searchWildcardsEnabled=True,
        output=["sysmapid", "name"],
    )
    names = [m["name"] for m in maps]
    assert len(names) == len(set(names))


def test_metrics_snapshot_pushes_values(zapi: ZabbixAPI, app_config: AppConfig) -> None:
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=42)
    TopologyBuilder(factory, gen, _TOPOLOGY).generate(TAG)

    pusher = MetricsPusher(zapi=zapi, seed=50, tag_prefix=TAG)
    pusher.push_snapshot()

    # Verify history exists for at least one generated host
    hosts: list[dict[str, str]] = zapi.host.get(
        tags=[{"tag": TAG, "value": "true"}],
        output=["hostid"],
        limit=1,
    )
    assert hosts, "Expected at least one generated host"
    hostid = hosts[0]["hostid"]

    items: list[dict[str, str]] = zapi.item.get(
        hostids=[hostid],
        output=["itemid"],
        filter={"type": 2},  # trapper
    )
    assert items, "Expected metric items on generated host"

    # MetricsPusher only pushes history for keys it knows about; check all items.
    history: list[dict[str, str]] = zapi.history.get(
        itemids=[i["itemid"] for i in items],
        output="extend",
        limit=1,
    )
    assert history, "Expected at least one history entry after push_snapshot"
