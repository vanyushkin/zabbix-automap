from __future__ import annotations

import logging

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


# ── Mode A — fixed canvas ───────────────────────────────────────────────────────
#
# Geometry reference (default LayoutConfig: padding=40, max_columns=6,
#   min_container_width=200, min_container_height=150):
#
#   Hosts are named "host-XX" (7 chars).
#   cell_w(icon) = max(icon, 7*7+30) = max(icon, 79)
#
#   For N hosts (all Russia), icon_size px:
#     cols = min(N, 6), rows = ceil(N/6)
#     Russia.width  = cols*(cell_w+40) + 80
#     Russia.height = rows*(icon_size+40) + 80
#     root.width    = Russia.width  + 80   (1 root col)
#     root.height   = Russia.height + 80
#
#   scale = min(map_w / root.width, map_h / root.height)
#   threshold(icon) = icon / (icon + 40)


def test_mode_a_small_topology_big_canvas_uses_large_icon() -> None:
    """5 hosts on 1920×1080 → icon=128, scale > 1.0.
    cell_w=max(128,79)=128; Russia.width=5*(128+40)+80=920; root.width=1040, root.height=368;
    scale=min(1920/1040,1080/368)=1.846 > threshold(128)=0.762."""
    engine = AdaptiveLayoutEngine()
    tree = _make_tree(host_count=5)
    result = engine.compute(
        tree,
        LayoutConfig(padding=40, host_size=48),
        MapConfig(auto_size=False, width=1920, height=1080),
    )
    assert result.host_size == 128
    assert result.scale > 1.0
    assert result.overflow is False


def test_mode_a_scale_satisfies_no_overlap_threshold() -> None:
    """For any non-overflow result: scale >= icon / (icon + padding)."""
    engine = AdaptiveLayoutEngine()
    tree = _make_tree(host_count=10)
    result = engine.compute(
        tree,
        LayoutConfig(padding=40, host_size=48),
        MapConfig(auto_size=False, width=1920, height=1080),
    )
    if not result.overflow:
        threshold = result.host_size / (result.host_size + 40)
        assert result.scale >= threshold


def test_mode_a_large_topology_small_canvas_uses_24px() -> None:
    """60 hosts on 400×315 → icon=24, no overlap (scale=0.375 == threshold=0.375).
    cell_w=max(24,79)=79; Russia.width=6*(79+40)+80=794; root.width=914, root.height=840;
    scale=min(400/914,315/840)=min(0.437,0.375)=0.375."""
    engine = AdaptiveLayoutEngine()
    tree = _make_tree(host_count=60)
    result = engine.compute(
        tree,
        LayoutConfig(padding=40, host_size=48),
        MapConfig(auto_size=False, width=400, height=315),
    )
    assert result.host_size == 24
    assert result.overflow is False


def test_mode_a_overflow_sets_flag_and_min_safe_dims() -> None:
    """200 hosts on 200×150 → overflow (scale≈0.063, threshold=0.375).
    cell_w=79; Russia.width=794; root.width≈914, root.height≈2376."""
    engine = AdaptiveLayoutEngine()
    tree = _make_tree(host_count=200)
    result = engine.compute(
        tree,
        LayoutConfig(padding=40, host_size=48),
        MapConfig(auto_size=False, width=200, height=150),
    )
    assert result.overflow is True
    assert result.host_size == 24
    assert result.min_safe_width > 200
    assert result.min_safe_height > 150


def test_mode_a_overflow_min_safe_zero_when_no_overflow() -> None:
    engine = AdaptiveLayoutEngine()
    tree = _make_tree(host_count=5)
    result = engine.compute(
        tree,
        LayoutConfig(padding=40, host_size=48),
        MapConfig(auto_size=False, width=1920, height=1080),
    )
    assert result.overflow is False
    assert result.min_safe_width == 0
    assert result.min_safe_height == 0


def test_mode_a_overflow_logs_warning(caplog: pytest.LogCaptureFixture) -> None:
    engine = AdaptiveLayoutEngine()
    tree = _make_tree(host_count=200)
    with caplog.at_level(logging.WARNING, logger="zabbix_automap.layout.adaptive"):
        result = engine.compute(
            tree,
            LayoutConfig(padding=40, host_size=48),
            MapConfig(auto_size=False, width=200, height=150),
        )
    assert result.overflow is True
    assert "overflow" in caplog.text.lower()


def test_mode_a_uses_map_cfg_dims_not_result_dims() -> None:
    """Mode A result.map_width/height match map_cfg, not tree dims."""
    engine = AdaptiveLayoutEngine()
    tree = _make_tree(host_count=5)
    result = engine.compute(
        tree,
        LayoutConfig(padding=40, host_size=48),
        MapConfig(auto_size=False, width=800, height=600),
    )
    assert result.map_width == 800
    assert result.map_height == 600
