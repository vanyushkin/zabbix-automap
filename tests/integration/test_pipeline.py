"""Integration tests for the new Pipeline against a live Zabbix.

These tests exercise the full path:

    TopologyGenerator (writes hosts) → Pipeline (reads hosts, renders maps)

The fixtures in :mod:`tests.integration.conftest` provide a session-scoped
Zabbix stack (via Docker) plus an ``AppConfig`` with two clients and four
rendered maps (one per client + admin overview).
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from zabbix_utils import ZabbixAPI

from zabbix_automap.cleanup.automap_cleanup import run_cleanup
from zabbix_automap.config.app import AppConfig
from zabbix_automap.generator.metrics.pusher import MetricsPusher
from zabbix_automap.generator.orchestrator import TopologyGenerator
from zabbix_automap.generator.zabbix_host_writer import ZabbixHostWriter
from zabbix_automap.pipeline import Pipeline
from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

TAG = "test-pipeline-generated"


@pytest.fixture(autouse=True)
def cleanup_after(zapi: ZabbixAPI, app_config: AppConfig) -> Generator[None, None, None]:
    yield
    renderer = ZabbixSysmapRenderer(
        zapi=zapi,
        automap_name_prefix=app_config.renderer.automap_name_prefix,
        automap_description_marker=app_config.renderer.automap_description_marker,
    )
    run_cleanup(
        zapi,
        renderer,
        map_marker=app_config.renderer.automap_description_marker,
        host_tag_key=TAG,
        host_tag_value_prefix="true",
    )


def _generate_hosts(zapi: ZabbixAPI, app_config: AppConfig) -> None:
    assert app_config.topology_spec is not None
    writer = ZabbixHostWriter(zapi=zapi)
    TopologyGenerator(writer=writer, tag_prefix=TAG).generate(app_config.topology_spec)


def test_full_pipeline_creates_maps(zapi: ZabbixAPI, app_config: AppConfig) -> None:
    _generate_hosts(zapi, app_config)

    pipeline = Pipeline(app_config, zapi=zapi)
    report = pipeline.run()

    assert not report.errors, f"Pipeline reported errors: {report.errors}"
    assert report.rendered, "Pipeline produced no maps"

    # Confirm each rendered map exists in Zabbix.
    for rendered in report.rendered:
        zmaps: list[dict[str, str]] = zapi.map.get(
            filter={"sysmapid": rendered.target_id}, output=["sysmapid", "name"]
        )
        assert len(zmaps) == 1
        assert zmaps[0]["name"] == rendered.name


def test_pipeline_idempotent(zapi: ZabbixAPI, app_config: AppConfig) -> None:
    """Two consecutive runs must converge to the same map count (no duplicates)."""
    _generate_hosts(zapi, app_config)

    first = Pipeline(app_config, zapi=zapi).run()
    second = Pipeline(app_config, zapi=zapi).run()

    assert {m.name for m in first.rendered} == {m.name for m in second.rendered}
    assert {m.target_id for m in first.rendered} == {m.target_id for m in second.rendered}

    prefix = app_config.renderer.automap_name_prefix
    maps: list[dict[str, str]] = zapi.map.get(
        search={"name": prefix},
        searchWildcardsEnabled=True,
        output=["sysmapid", "name"],
    )
    names = [m["name"] for m in maps]
    assert len(names) == len(set(names)), f"duplicate map names: {names}"


def test_metrics_snapshot_pushes_values(zapi: ZabbixAPI, app_config: AppConfig) -> None:
    _generate_hosts(zapi, app_config)

    pusher = MetricsPusher(zapi=zapi, seed=50, tag_prefix=TAG)
    pusher.push_snapshot()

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

    history: list[dict[str, str]] = zapi.history.get(
        itemids=[i["itemid"] for i in items],
        output="extend",
        limit=1,
    )
    assert history, "Expected at least one history entry after push_snapshot"
