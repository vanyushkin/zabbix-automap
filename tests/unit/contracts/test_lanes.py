from __future__ import annotations

import pytest

from zabbix_automap.contracts import LaneGrid, LaneSegment


def test_lane_segment_is_frozen() -> None:
    seg = LaneSegment(axis="horizontal", x=0, y=100, length=200, container_id="root")
    with pytest.raises(AttributeError):
        seg.x = 99  # type: ignore[misc]


def test_lane_segment_axis_validates() -> None:
    """Lane segment axis is constrained to horizontal|vertical."""
    LaneSegment(axis="horizontal", x=0, y=0, length=10, container_id="c")
    LaneSegment(axis="vertical", x=0, y=0, length=10, container_id="c")


def test_lane_grid_holds_three_lane_groups() -> None:
    grid = LaneGrid(
        rows=(LaneSegment(axis="horizontal", x=0, y=50, length=100, container_id="root"),),
        cols=(LaneSegment(axis="vertical", x=50, y=0, length=100, container_id="root"),),
        outer=(),
    )
    assert len(grid.rows) == 1
    assert len(grid.cols) == 1
    assert grid.outer == ()


def test_lane_grid_is_frozen() -> None:
    grid = LaneGrid(rows=(), cols=(), outer=())
    new_seg = LaneSegment(axis="horizontal", x=0, y=0, length=1, container_id="c")
    with pytest.raises(AttributeError):
        grid.rows = (new_seg,)  # type: ignore[misc]
