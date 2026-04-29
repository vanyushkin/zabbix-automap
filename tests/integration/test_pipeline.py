# tests/integration/test_pipeline.py
from __future__ import annotations

from collections.abc import Generator

import pytest
from zabbix_utils import ZabbixAPI

from zabbix_automap.builder.graph import build_tree
from zabbix_automap.collector.zabbix import collect_hosts
from zabbix_automap.config.schema import AppConfig
from zabbix_automap.generator.cleanup import cleanup_generated
from zabbix_automap.generator.factory import ZabbixFactory
from zabbix_automap.generator.metadata import HostMetadataGenerator
from zabbix_automap.generator.metrics.pusher import MetricsPusher
from zabbix_automap.generator.presets.datacenter import DatacenterPreset
from zabbix_automap.generator.presets.network import NetworkPresetBuilder
from zabbix_automap.layout.engine import compute_layout
from zabbix_automap.renderer.zabbix_sysmap import ZabbixSysmapRenderer

TAG = "test-automap-generated"


@pytest.fixture(autouse=True)
def cleanup_after(zapi: ZabbixAPI, app_config: AppConfig) -> Generator[None, None, None]:
    yield
    cleanup_generated(zapi, TAG, app_config.map.name_prefix)


def test_full_pipeline_creates_maps(zapi: ZabbixAPI, app_config: AppConfig) -> None:
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=42)
    DatacenterPreset(factory, gen).generate(20, TAG)

    hosts = collect_hosts(app_config.zabbix, app_config.connectivity)
    tree = build_tree(hosts, app_config.grouping, app_config.connectivity)
    compute_layout(tree, app_config.layout)

    renderer = ZabbixSysmapRenderer(zapi=zapi, map_cfg=app_config.map, layout_cfg=app_config.layout)
    renderer.render_global(tree)
    renderer.render_hierarchical(tree)

    maps: list[dict[str, str]] = zapi.map.get(
        filter={"name": app_config.map.global_map_name}, output=["sysmapid"]
    )
    assert len(maps) == 1


def test_pipeline_idempotent(zapi: ZabbixAPI, app_config: AppConfig) -> None:
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=42)
    DatacenterPreset(factory, gen).generate(10, TAG)

    for _ in range(2):
        hosts = collect_hosts(app_config.zabbix, app_config.connectivity)
        tree = build_tree(hosts, app_config.grouping, app_config.connectivity)
        compute_layout(tree, app_config.layout)
        renderer = ZabbixSysmapRenderer(
            zapi=zapi, map_cfg=app_config.map, layout_cfg=app_config.layout
        )
        renderer.render_global(tree)
        renderer.render_hierarchical(tree)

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
    NetworkPresetBuilder(factory, gen).generate(30, TAG)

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
        limit=1,
    )
    assert items, "Expected metric items on generated host"

    history: list[dict[str, str]] = zapi.history.get(
        itemids=[items[0]["itemid"]],
        output="extend",
        limit=1,
    )
    assert history, "Expected at least one history entry after push_snapshot"
