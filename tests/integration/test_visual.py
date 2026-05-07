from __future__ import annotations

import os
import re
from collections.abc import Generator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Page
from zabbix_utils import ZabbixAPI

from zabbix_automap.builder.graph import build_tree
from zabbix_automap.collector.zabbix import collect_hosts
from zabbix_automap.config.schema import AppConfig
from zabbix_automap.generator.cleanup import cleanup_generated
from zabbix_automap.generator.factory import ZabbixFactory
from zabbix_automap.generator.metadata import HostMetadataGenerator
from zabbix_automap.generator.presets.topology import TopologyBuilder
from zabbix_automap.layout.adaptive import AdaptiveLayoutEngine
from zabbix_automap.renderer.zabbix_sysmap import ZabbixSysmapRenderer

_ZABBIX_URL = os.getenv("ZABBIX_URL", "http://localhost:8080")
_ZABBIX_USER = os.getenv("ZABBIX_USER", "Admin")
_ZABBIX_PASSWORD = os.getenv("ZABBIX_PASSWORD", "zabbix")

_SCREENSHOTS = Path(__file__).parent / "screenshots" / datetime.now().strftime("%Y%m%d_%H%M%S")
_TAG = "test-visual-generated"


@pytest.fixture(scope="session")
def generated_maps(zapi: ZabbixAPI, app_config: AppConfig) -> Generator[dict[str, str], None, None]:
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=app_config.generator.seed)
    TopologyBuilder(factory, gen, app_config.generator.topology).generate(_TAG)

    # Filter to generated hosts only; Zabbix default hosts (e.g. "Zabbix server")
    # have no inventory fields and produce spurious "Unknown" containers that
    # are unrelated to what the visual test is checking.
    generated_hostids: set[str] = {
        h["hostid"]
        for h in zapi.host.get(
            tags=[{"tag": _TAG, "value": "true"}],
            output=["hostid"],
        )
    }
    hosts = [
        h
        for h in collect_hosts(app_config.zabbix, app_config.connectivity)
        if h.host_id in generated_hostids
    ]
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


# ─── Layout integrity helpers ─────────────────────────────────────────────────

_Rect = dict[str, float]

# JS snippet that returns SVG geometry relative to the SVG element's own origin.
_JS_GEOMETRY = """() => {
    const svg = document.querySelector('svg');
    if (!svg) return null;
    const svgR = svg.getBoundingClientRect();
    const rel = el => {
        const r = el.getBoundingClientRect();
        return {x: r.left - svgR.left, y: r.top - svgR.top, w: r.width, h: r.height};
    };
    // Only capture images whose immediate parent has few <text> siblings — this
    // targets actual host-icon <image> elements and excludes Zabbix status-overlay
    // icons that are siblings of every label in the same flat map <g> container.
    const images = [...svg.querySelectorAll('image')]
        .filter(img => {
            const r = img.getBoundingClientRect();
            if (r.width <= 8 || r.height <= 8) return false;
            const parent = img.parentElement;
            const sibTextCount = parent ? parent.querySelectorAll('text').length : 0;
            return sibTextCount <= 3;
        })
        .map(rel);
    // Measure only the first <tspan> child (the element label our layout controls).
    // Zabbix appends active-problem descriptions as extra tspans; those extend the
    // bounding box outside the viewport but are not our layout concern.
    const texts = [...svg.querySelectorAll('text')]
        .filter(el => el.textContent.trim().length > 0)
        .map(el => {
            const firstSpan = el.querySelector(':scope > tspan:first-child');
            const measEl = firstSpan || el;
            return {...rel(measEl), text: measEl.textContent.trim().slice(0, 80)};
        })
        .filter(r => r.w > 0 && r.h > 0);
    return {svgW: svgR.width, svgH: svgR.height, images, texts};
}"""


def _to_rect(d: dict[str, Any]) -> _Rect:
    return {"x": float(d["x"]), "y": float(d["y"]), "w": float(d["w"]), "h": float(d["h"])}


def _overlaps(a: _Rect, b: _Rect, gap: float = 3.0) -> bool:
    """True if two rects overlap; gap absorbs sub-pixel rounding."""
    return (
        a["x"] + gap < b["x"] + b["w"]
        and a["x"] + a["w"] - gap > b["x"]
        and a["y"] + gap < b["y"] + b["h"]
        and a["y"] + a["h"] - gap > b["y"]
    )


def _coverage(inner: _Rect, outer: _Rect) -> float:
    """Fraction 0–1 of 'inner' area that falls inside 'outer'."""
    ix = max(inner["x"], outer["x"])
    iy = max(inner["y"], outer["y"])
    iw = min(inner["x"] + inner["w"], outer["x"] + outer["w"]) - ix
    ih = min(inner["y"] + inner["h"], outer["y"] + outer["h"]) - iy
    if iw <= 0 or ih <= 0 or inner["w"] <= 0 or inner["h"] <= 0:
        return 0.0
    return (iw * ih) / (inner["w"] * inner["h"])


def _check_layout_integrity(page: Page, name: str) -> None:
    """Assert that the rendered sysmap meets layout quality requirements:

    1. Host icons do not overlap each other.
    2. All text labels are fully within the SVG viewport.
    3. No two text labels overlap each other.
    4. No text label is significantly covered by a host icon — ensures link-line
       indicator values (throughput, status) remain visible.
    """
    raw: Any = page.evaluate(_JS_GEOMETRY)
    assert raw is not None, f"Map '{name}': SVG not found"

    images: list[_Rect] = [_to_rect(d) for d in raw["images"]]
    texts_raw: list[dict[str, Any]] = raw["texts"]
    # Zabbix renders active-trigger descriptions (e.g. "Linux: High CPU utilization
    # (over 90% for 5m)") as separate <text> elements next to map elements. These
    # contain parentheses and natural-language phrases — none of our layout labels
    # do. Filter them out: their position is determined by Zabbix, not our layout.
    texts_raw = [d for d in texts_raw if "(" not in str(d["text"])]
    texts: list[_Rect] = [_to_rect(d) for d in texts_raw]
    labels: list[str] = [str(d["text"]) for d in texts_raw]
    svgW: float = float(raw["svgW"])
    svgH: float = float(raw["svgH"])

    # ── 1. Host icons must not overlap each other ────────────────────────────
    for i in range(len(images)):
        for j in range(i + 1, len(images)):
            a, b = images[i], images[j]
            assert not _overlaps(a, b), (
                f"Map '{name}': host icons overlap — "
                f"icon[{i}] at ({a['x']:.0f},{a['y']:.0f}) "
                f"overlaps icon[{j}] at ({b['x']:.0f},{b['y']:.0f})"
            )

    # ── 2. All labels must lie fully within the SVG viewport ─────────────────
    # EDGE_TOP is larger than the horizontal edges because Zabbix renders link
    # indicator values ("Unknown") at the midpoint of connectivity lines; when a
    # line runs near the top of the canvas the label can sit a few pixels above
    # the SVG origin without being a real layout defect.
    EDGE = 4.0
    EDGE_TOP = 16.0
    for t, lbl in zip(texts, labels, strict=True):
        assert t["x"] >= -EDGE, f"Map '{name}': {lbl!r} clipped on left"
        assert t["x"] + t["w"] <= svgW + EDGE, f"Map '{name}': {lbl!r} clipped on right"
        assert t["y"] >= -EDGE_TOP, f"Map '{name}': {lbl!r} clipped on top"
        assert t["y"] + t["h"] <= svgH + EDGE, f"Map '{name}': {lbl!r} clipped on bottom"

    # ── 3. No two text labels should overlap each other ──────────────────────
    # Exception: link-line speed labels (↑/↓ throughput values) are placed by
    # Zabbix at line midpoints — their positions are not under our layout control,
    # so overlaps between two speed labels on parallel links are acceptable.
    _speed_re = re.compile(r"[↑↓]")

    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            if _speed_re.search(labels[i]) and _speed_re.search(labels[j]):
                continue  # both are link-speed labels; Zabbix places them, not us
            assert not _overlaps(texts[i], texts[j]), (
                f"Map '{name}': labels overlap — {labels[i]!r} overlaps {labels[j]!r}"
            )

    # ── 4. No label may be significantly covered by a host icon ──────────────
    # Primary target: link-line indicator values (throughput, status) rendered along
    # connectivity lines should remain legible.
    COVER_MAX = 0.55
    for ti, t in enumerate(texts):
        for img in images:
            cov = _coverage(t, img)
            assert cov < COVER_MAX, (
                f"Map '{name}': label {labels[ti]!r} is {cov:.0%} obscured by a host icon"
            )


def _screenshot(page: Page, name: str) -> None:
    _SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    safe = name.replace("/", "_").replace(" ", "_")
    page.locator("svg").first.wait_for(state="visible")
    # Expand viewport to fit the full SVG; viewport stays expanded for the geometry check.
    svg_size: Any = page.evaluate("""() => {
        const s = document.querySelector('svg');
        return s ? {w: s.width.baseVal.value, h: s.height.baseVal.value} : null;
    }""")
    if svg_size:
        page.set_viewport_size(
            {
                "width": max(1280, int(svg_size["w"]) + 200),
                "height": max(720, int(svg_size["h"]) + 100),
            }
        )
    page.screenshot(path=str(_SCREENSHOTS / f"{safe}.png"))


def _push_metrics(zapi: ZabbixAPI, app_config: AppConfig, seed: int) -> None:
    from zabbix_automap.generator.metrics.pusher import MetricsPusher

    pusher = MetricsPusher(
        zapi=zapi,
        seed=seed,
        tag_prefix=_TAG,
    )
    pusher.push_snapshot()


@pytest.mark.parametrize("metrics_seed", [42, 90])
def test_global_map(
    logged_in_page: Page,
    generated_maps: dict[str, str],
    app_config: AppConfig,
    zapi: ZabbixAPI,
    metrics_seed: int,
) -> None:
    _push_metrics(zapi, app_config, metrics_seed)
    sysmapid = generated_maps[app_config.map.global_map_name]
    logged_in_page.goto(f"{_ZABBIX_URL}/zabbix.php?action=map.view&sysmapid={sysmapid}&scale=100")
    logged_in_page.wait_for_selector("svg", timeout=10_000)

    svg = logged_in_page.locator("svg").first
    assert svg.locator("image").count() >= 1, "Expected at least one host element"
    assert svg.locator("polyline, line, path").count() >= 1, "Expected topology links"
    assert logged_in_page.locator(".msg-bad").count() == 0, "Error element found"

    _screenshot(logged_in_page, f"{app_config.map.global_map_name}_seed{metrics_seed}")
    _check_layout_integrity(logged_in_page, app_config.map.global_map_name)


@pytest.mark.parametrize("metrics_seed", [42, 90])
def test_hierarchical_maps(
    logged_in_page: Page,
    generated_maps: dict[str, str],
    app_config: AppConfig,
    zapi: ZabbixAPI,
    metrics_seed: int,
) -> None:
    _push_metrics(zapi, app_config, metrics_seed)
    for name, sysmapid in generated_maps.items():
        logged_in_page.goto(
            f"{_ZABBIX_URL}/zabbix.php?action=map.view&sysmapid={sysmapid}&scale=100"
        )
        logged_in_page.wait_for_selector("svg", timeout=10_000)

        svg = logged_in_page.locator("svg").first
        assert svg.locator("> *").count() > 0, f"Map '{name}' SVG is empty"
        assert logged_in_page.locator(".msg-bad").count() == 0, f"Error on map '{name}'"

        _screenshot(logged_in_page, f"{name}_seed{metrics_seed}")
        _check_layout_integrity(logged_in_page, name)
