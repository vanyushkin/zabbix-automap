"""Shared fixtures and helpers for routing tests."""

from __future__ import annotations

from zabbix_automap.contracts import Geometry
from zabbix_automap.routing._bitmap import ObstacleBitmap


def make_empty_bitmap(width: int = 200, height: int = 200, cell_size: int = 4) -> ObstacleBitmap:
    """Empty (no obstacles) bitmap, sized for grid algorithms."""
    return ObstacleBitmap(canvas_w=width, canvas_h=height, cell_size=cell_size)


def make_walled_bitmap(width: int = 200, height: int = 200, cell_size: int = 4) -> ObstacleBitmap:
    """Bitmap with target (cell 10,10) fully surrounded by obstacles."""
    bm = ObstacleBitmap(canvas_w=width, canvas_h=height, cell_size=cell_size)
    cs = cell_size
    # mark a 1-cell-thick ring of obstacles around cell (10, 10)
    for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
        bm.mark_obstacle(Geometry(x=(10 + dx) * cs, y=(10 + dy) * cs, width=cs, height=cs))
    return bm
