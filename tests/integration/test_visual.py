from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from playwright.sync_api import Page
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
from zabbix_automap.generator.presets.topology import TopologyBuilder
from zabbix_automap.layout.adaptive import AdaptiveLayoutEngine
from zabbix_automap.renderer.zabbix_sysmap import ZabbixSysmapRenderer

_ZABBIX_URL = os.getenv("ZABBIX_URL", "http://localhost:8080")
_ZABBIX_USER = os.getenv("ZABBIX_USER", "Admin")
_ZABBIX_PASSWORD = os.getenv("ZABBIX_PASSWORD", "zabbix")

_SCREENSHOTS = Path(__file__).parent / "screenshots"
_TAG = "test-visual-generated"
_SEED = 42

_TOPOLOGY = [
    CityConfig(
        location="Russia",
        city="Moscow",
        blocks=[
            RouterBlockConfig(peer_cities=["Frankfurt"]),
            HypervisorBlockConfig(mode="large", vms_per_subnet=3),
        ],
    ),
    CityConfig(
        location="Russia",
        city="SPb",
        blocks=[
            RouterBlockConfig(peer_cities=["Frankfurt"]),
            ServerGroupConfig(count=5),
        ],
    ),
    CityConfig(
        location="Germany",
        city="Frankfurt",
        blocks=[
            RouterBlockConfig(peer_cities=["Moscow", "SPb"]),
            HypervisorBlockConfig(mode="small", vms_per_subnet=3),
            ServerGroupConfig(count=3),
        ],
    ),
]


@pytest.fixture(scope="session")
def generated_maps(zapi: ZabbixAPI, app_config: AppConfig) -> Generator[dict[str, str], None, None]:
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=_SEED)
    TopologyBuilder(factory, gen, _TOPOLOGY).generate(_TAG)

    hosts = collect_hosts(app_config.zabbix, app_config.connectivity)
    tree = build_tree(hosts, app_config.grouping, app_config.connectivity)
    result = AdaptiveLayoutEngine().compute(tree, app_config.layout, app_config.map)

    renderer = ZabbixSysmapRenderer(zapi=zapi, map_cfg=app_config.map, layout_cfg=app_config.layout)
    renderer.render_global(tree, result)
    renderer.render_hierarchical(tree, result)

    all_maps: list[dict[str, str]] = zapi.map.get(output=["sysmapid", "name"])
    prefix = app_config.map.name_prefix
    global_name = app_config.map.global_map_name
    root_name = app_config.map.root_name
    yield {
        m["name"]: str(m["sysmapid"])
        for m in all_maps
        if m["name"].startswith(f"{prefix}:") or m["name"] == global_name or m["name"] == root_name
    }
    cleanup_generated(zapi, _TAG, app_config.map.name_prefix)


@pytest.fixture
def logged_in_page(page: Page) -> Page:
    page.set_viewport_size({"width": 1280, "height": 720})
    page.goto(_ZABBIX_URL)
    page.fill("#name", _ZABBIX_USER)
    page.fill("#password", _ZABBIX_PASSWORD)
    page.click("button[type=submit]")
    page.wait_for_load_state("networkidle")
    page.wait_for_url("**/zabbix.php**", timeout=10_000)
    return page


def _screenshot(page: Page, name: str) -> None:
    _SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    safe = name.replace("/", "_").replace(" ", "_")
    svg = page.locator("svg").first
    svg.wait_for(state="visible")
    svg.screenshot(path=str(_SCREENSHOTS / f"{safe}.png"))


def test_global_map(
    logged_in_page: Page,
    generated_maps: dict[str, str],
    app_config: AppConfig,
) -> None:
    sysmapid = generated_maps[app_config.map.global_map_name]
    logged_in_page.goto(f"{_ZABBIX_URL}/zabbix.php?action=map.view&sysmapid={sysmapid}&scale=50")
    logged_in_page.wait_for_selector("svg", timeout=10_000)

    svg = logged_in_page.locator("svg").first
    assert svg.locator("image").count() >= 1, "Expected at least one host element"
    assert svg.locator("polyline, line, path").count() >= 1, "Expected topology links"
    assert logged_in_page.locator(".msg-bad").count() == 0, "Error element found"

    _screenshot(logged_in_page, app_config.map.global_map_name)


def test_hierarchical_maps(
    logged_in_page: Page,
    generated_maps: dict[str, str],
    app_config: AppConfig,
) -> None:
    for name, sysmapid in generated_maps.items():
        logged_in_page.goto(
            f"{_ZABBIX_URL}/zabbix.php?action=map.view&sysmapid={sysmapid}&scale=50"
        )
        logged_in_page.wait_for_selector("svg", timeout=10_000)

        svg = logged_in_page.locator("svg").first
        assert svg.locator("> *").count() > 0, f"Map '{name}' SVG is empty"
        assert logged_in_page.locator(".msg-bad").count() == 0, f"Error on map '{name}'"

        _screenshot(logged_in_page, name)
