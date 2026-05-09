from __future__ import annotations

from zabbix_automap.contracts import Geometry
from zabbix_automap.routing._bitmap import ObstacleBitmap


def test_bitmap_marks_geometry_as_obstacle() -> None:
    bm = ObstacleBitmap(canvas_w=100, canvas_h=100, cell_size=10)
    bm.mark_obstacle(Geometry(x=20, y=20, width=20, height=20))
    assert bm.is_obstacle(25, 25) is True
    assert bm.is_obstacle(15, 15) is False
    assert bm.is_obstacle(45, 45) is False


def test_bitmap_is_free_rect_returns_true_for_empty_area() -> None:
    bm = ObstacleBitmap(canvas_w=200, canvas_h=200, cell_size=10)
    assert bm.is_free_rect(cx=100, cy=100, w=40, h=40) is True


def test_bitmap_is_free_rect_returns_false_when_overlap() -> None:
    bm = ObstacleBitmap(canvas_w=200, canvas_h=200, cell_size=10)
    bm.mark_obstacle(Geometry(x=90, y=90, width=20, height=20))
    assert bm.is_free_rect(cx=100, cy=100, w=40, h=40) is False


def test_bitmap_find_nearest_free_returns_input_when_already_free() -> None:
    bm = ObstacleBitmap(canvas_w=200, canvas_h=200, cell_size=10)
    found = bm.find_nearest_free(cx=100, cy=100, label_w=40, label_h=40, max_radius=80)
    assert found == (100, 100)


def test_bitmap_find_nearest_free_returns_none_when_no_space() -> None:
    bm = ObstacleBitmap(canvas_w=80, canvas_h=80, cell_size=10)
    bm.mark_obstacle(Geometry(x=0, y=0, width=80, height=80))
    found = bm.find_nearest_free(cx=40, cy=40, label_w=30, label_h=30, max_radius=20)
    assert found is None


def test_bitmap_find_nearest_free_searches_around_obstacle() -> None:
    bm = ObstacleBitmap(canvas_w=400, canvas_h=400, cell_size=10)
    bm.mark_obstacle(Geometry(x=180, y=180, width=40, height=40))
    found = bm.find_nearest_free(cx=200, cy=200, label_w=40, label_h=40, max_radius=120)
    assert found is not None
    fx, fy = found
    assert not (180 <= fx <= 220 and 180 <= fy <= 220)


# ---------------------------------------------------------------------------
# mark_label_zone
# ---------------------------------------------------------------------------


def test_mark_label_zone_blocks_below_icon() -> None:
    """Label zone directly below an icon must be marked as obstacle."""
    bm = ObstacleBitmap(canvas_w=200, canvas_h=200, cell_size=4)
    # icon at (50, 50), 24×24, label height 16
    bm.mark_label_zone(icon_x=50, icon_y=50, icon_w=24, icon_h=24, label_height=16)
    # cell INSIDE label band → obstacle
    assert bm.is_obstacle(60, 80) is True


def test_mark_label_zone_does_not_block_above_icon() -> None:
    bm = ObstacleBitmap(canvas_w=200, canvas_h=200, cell_size=4)
    bm.mark_label_zone(icon_x=50, icon_y=50, icon_w=24, icon_h=24, label_height=16)
    # area ABOVE icon → free
    assert bm.is_obstacle(60, 30) is False


def test_mark_label_zone_does_not_block_well_below() -> None:
    bm = ObstacleBitmap(canvas_w=200, canvas_h=200, cell_size=4)
    bm.mark_label_zone(icon_x=50, icon_y=50, icon_w=24, icon_h=24, label_height=16)
    # icon bottom = 50+24=74; label runs 74..90; check well below at 120
    assert bm.is_obstacle(60, 120) is False


def test_mark_label_zone_idempotent() -> None:
    bm = ObstacleBitmap(canvas_w=200, canvas_h=200, cell_size=4)
    bm.mark_label_zone(icon_x=50, icon_y=50, icon_w=24, icon_h=24, label_height=16)
    bm.mark_label_zone(icon_x=50, icon_y=50, icon_w=24, icon_h=24, label_height=16)
    assert bm.is_obstacle(60, 80) is True


# ---------------------------------------------------------------------------
# is_free_cell + cell_size
# ---------------------------------------------------------------------------


def test_is_free_cell_empty_grid_all_free() -> None:
    bm = ObstacleBitmap(canvas_w=200, canvas_h=200, cell_size=4)
    assert bm.is_free_cell(0, 0)
    assert bm.is_free_cell(10, 10)


def test_is_free_cell_out_of_bounds_returns_false() -> None:
    bm = ObstacleBitmap(canvas_w=200, canvas_h=200, cell_size=4)
    assert not bm.is_free_cell(-1, 0)
    assert not bm.is_free_cell(0, -1)
    assert not bm.is_free_cell(1000, 0)
    assert not bm.is_free_cell(0, 1000)


def test_is_free_cell_after_mark_obstacle() -> None:
    bm = ObstacleBitmap(canvas_w=200, canvas_h=200, cell_size=4)
    # icon at (40,40) 8x8 → cells (10,10) and (11,10), (10,11), (11,11)
    bm.mark_obstacle(Geometry(x=40, y=40, width=8, height=8))
    assert not bm.is_free_cell(10, 10)
    assert bm.is_free_cell(0, 0)


def test_cell_size_property() -> None:
    bm = ObstacleBitmap(canvas_w=200, canvas_h=200, cell_size=4)
    assert bm.cell_size == 4


def test_mark_label_zone_full_width() -> None:
    """Dead zone spans the FULL icon width."""
    bm = ObstacleBitmap(canvas_w=200, canvas_h=200, cell_size=4)
    bm.mark_label_zone(icon_x=50, icon_y=50, icon_w=24, icon_h=24, label_height=16)
    # left edge of dead zone (x=50) → obstacle
    assert bm.is_obstacle(50, 80) is True
    # right edge of dead zone (x=50+24-1=73) → obstacle
    assert bm.is_obstacle(73, 80) is True
    # outside (x=80) → free
    assert bm.is_obstacle(80, 80) is False
