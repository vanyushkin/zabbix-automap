from __future__ import annotations

import pytest

from tests.conftest import make_host
from zabbix_automap.builder.graph import build_tree
from zabbix_automap.config.schema import (
    ConnectivityConfig,
    GroupingConfig,
    GroupingLevel,
    LayoutConfig,
    MapConfig,
)
from zabbix_automap.layout.adaptive import (
    ICON_SIZES,
    AdaptiveLayoutEngine,
    AdaptiveResult,
    best_icon_size,
)
from zabbix_automap.models import HierarchyTree

# ── best_icon_size ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "cell_px,expected",
    [
        (0.0, 24),
        (23.9, 24),
        (24.0, 24),
        (25.0, 24),
        (47.9, 24),
        (48.0, 48),
        (63.9, 48),
        (64.0, 64),
        (95.9, 64),
        (96.0, 96),
        (127.9, 96),
        (128.0, 128),
        (200.0, 128),
    ],
)
def test_best_icon_size(cell_px: float, expected: int) -> None:
    assert best_icon_size(cell_px) == expected


def test_icon_sizes_ascending() -> None:
    assert sorted(ICON_SIZES) == ICON_SIZES


def test_adaptive_result_safe_dim_defaults() -> None:
    r = AdaptiveResult(host_size=48, scale=1.0, map_width=1920, map_height=1080, overflow=False)
    assert r.min_safe_width == 0
    assert r.min_safe_height == 0


# ── Helpers ────────────────────────────────────────────────────────────────────


def _grouping() -> GroupingConfig:
    return GroupingConfig(
        strategy="inventory",
        levels=[GroupingLevel(inventory_field="location")],
        fallback_label="Unknown",
    )


def _conn() -> ConnectivityConfig:
    return ConnectivityConfig(internet_node=False)


def _make_tree(host_count: int = 5) -> HierarchyTree:
    hosts = [
        make_host(str(i), f"host-{i:02d}", inventory={"location": "Russia"})
        for i in range(host_count)
    ]
    return build_tree(hosts, _grouping(), _conn())


# ── Mode B — auto canvas ────────────────────────────────────────────────────────


def test_mode_b_scale_is_1() -> None:
    engine = AdaptiveLayoutEngine()
    tree = _make_tree(host_count=5)
    result = engine.compute(tree, LayoutConfig(padding=40, host_size=48), MapConfig(auto_size=True))
    assert result.scale == 1.0


def test_mode_b_overflow_is_false() -> None:
    engine = AdaptiveLayoutEngine()
    tree = _make_tree(host_count=5)
    result = engine.compute(tree, LayoutConfig(padding=40, host_size=48), MapConfig(auto_size=True))
    assert result.overflow is False


def test_mode_b_canvas_equals_content_dims() -> None:
    engine = AdaptiveLayoutEngine()
    tree = _make_tree(host_count=5)
    result = engine.compute(tree, LayoutConfig(padding=40, host_size=48), MapConfig(auto_size=True))
    assert result.map_width == tree.root.width
    assert result.map_height == tree.root.height


def test_mode_b_host_size_matches_layout_config() -> None:
    """Mode B uses the operator's quality preference, not a derived icon size."""
    engine = AdaptiveLayoutEngine()
    tree = _make_tree(host_count=5)
    result = engine.compute(tree, LayoutConfig(padding=40, host_size=96), MapConfig(auto_size=True))
    assert result.host_size == 96
