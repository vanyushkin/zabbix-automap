"""Tests for grid coordinate helpers."""

from __future__ import annotations

import pytest

from zabbix_automap.routing._grid import (
    GridCoord,
    cell_center_px,
    is_bend,
    neighbors_4,
    pixel_to_cell,
)


def test_pixel_to_cell_at_origin() -> None:
    assert pixel_to_cell(0, 0, cell_size=4) == GridCoord(0, 0)


def test_pixel_to_cell_floors() -> None:
    assert pixel_to_cell(7, 11, cell_size=4) == GridCoord(1, 2)


def test_cell_center_pixel_returns_midpoint() -> None:
    assert cell_center_px(GridCoord(2, 3), cell_size=4) == (10, 14)


def test_neighbors_4_returns_4_orthogonal() -> None:
    n = neighbors_4(GridCoord(5, 5))
    assert set(n) == {
        GridCoord(4, 5),
        GridCoord(6, 5),
        GridCoord(5, 4),
        GridCoord(5, 6),
    }


@pytest.mark.parametrize(
    ("prev_dir", "this_dir", "expected_bend"),
    [
        ((1, 0), (1, 0), False),  # straight horizontal
        ((0, 1), (0, 1), False),  # straight vertical
        ((1, 0), (0, 1), True),  # right then down → bend
        ((1, 0), (-1, 0), False),  # 180° reversal not a "bend" for cost purposes
    ],
)
def test_is_bend(
    prev_dir: tuple[int, int],
    this_dir: tuple[int, int],
    expected_bend: bool,
) -> None:
    assert is_bend(prev_dir, this_dir) == expected_bend


def test_is_bend_handles_no_prev_dir() -> None:
    # First step has no previous direction → never a bend
    assert is_bend(None, (1, 0)) is False
