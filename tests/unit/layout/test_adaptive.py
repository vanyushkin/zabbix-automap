from __future__ import annotations

import pytest

from zabbix_automap.layout.adaptive import (
    ICON_SIZES,
    AdaptiveResult,
    best_icon_size,
)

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
