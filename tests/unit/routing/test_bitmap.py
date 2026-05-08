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
