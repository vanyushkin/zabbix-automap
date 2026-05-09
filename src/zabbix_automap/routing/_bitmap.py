"""Obstacle rasterization shared between routing strategies.

Both lane-track and gap-fill need to know which canvas cells are
occupied by icons or label-zones. This helper rasterizes ``Geometry``
into a coarse boolean grid (cell ≈ icon_size/4) and offers free-area
queries.
"""

from __future__ import annotations

from collections import deque

from zabbix_automap.contracts import Geometry


class ObstacleBitmap:
    """Coarse boolean grid over the canvas. ``True`` = obstacle."""

    def __init__(self, *, canvas_w: int, canvas_h: int, cell_size: int) -> None:
        if cell_size <= 0:
            raise ValueError(f"cell_size must be positive, got {cell_size}")
        self._canvas_w = canvas_w
        self._canvas_h = canvas_h
        self._cell = cell_size
        self._cols = max(1, (canvas_w + cell_size - 1) // cell_size)
        self._rows = max(1, (canvas_h + cell_size - 1) // cell_size)
        self._grid: list[list[bool]] = [[False] * self._cols for _ in range(self._rows)]

    def _cell_coords(self, x: int, y: int) -> tuple[int, int]:
        col = max(0, min(self._cols - 1, x // self._cell))
        row = max(0, min(self._rows - 1, y // self._cell))
        return col, row

    def mark_obstacle(self, g: Geometry) -> None:
        """Mark every cell whose interior overlaps ``g`` as obstacle."""
        c0, r0 = self._cell_coords(g.x, g.y)
        c1, r1 = self._cell_coords(g.x + g.width - 1, g.y + g.height - 1)
        for r in range(r0, r1 + 1):
            for c in range(c0, c1 + 1):
                self._grid[r][c] = True

    def mark_label_zone(
        self,
        *,
        icon_x: int,
        icon_y: int,
        icon_w: int,
        icon_h: int,
        label_height: int,
    ) -> None:
        """Mark the rectangular label dead-zone directly below an icon.

        The dead zone spans the full icon width and runs from the icon's
        bottom edge down by ``label_height`` pixels. Treated as a hard
        obstacle for routing AND for waypoint-label placement, ensuring
        that no other element label may collide with this host's label.
        """
        self.mark_obstacle(
            Geometry(x=icon_x, y=icon_y + icon_h, width=icon_w, height=label_height),
        )

    def is_obstacle(self, x: int, y: int) -> bool:
        """Return True if the cell at pixel coordinates (x, y) is an obstacle."""
        c, r = self._cell_coords(x, y)
        return self._grid[r][c]

    def is_free_cell(self, cx: int, cy: int) -> bool:
        """True iff the cell at integer cell coords is in-bounds and not an obstacle."""
        if cx < 0 or cy < 0 or cx >= self._cols or cy >= self._rows:
            return False
        return not self._grid[cy][cx]

    @property
    def cell_size(self) -> int:
        """The pixel size of one grid cell."""
        return self._cell

    def is_free_rect(self, *, cx: int, cy: int, w: int, h: int) -> bool:
        """True iff the rect centered at (cx,cy) with width/height has no obstacle cells."""
        x0 = cx - w // 2
        y0 = cy - h // 2
        c0, r0 = self._cell_coords(x0, y0)
        c1, r1 = self._cell_coords(x0 + w - 1, y0 + h - 1)
        for r in range(r0, r1 + 1):
            for c in range(c0, c1 + 1):
                if self._grid[r][c]:
                    return False
        return True

    def find_nearest_free(
        self, *, cx: int, cy: int, label_w: int, label_h: int, max_radius: int
    ) -> tuple[int, int] | None:
        """BFS for nearest center where ``label_w × label_h`` rect is free.

        Returns ``(x, y)`` in canvas coordinates, or None if no free area
        within ``max_radius`` exists.
        """
        if self.is_free_rect(cx=cx, cy=cy, w=label_w, h=label_h):
            return (cx, cy)

        start_c, start_r = self._cell_coords(cx, cy)
        max_cells = max(1, max_radius // self._cell)
        seen: set[tuple[int, int]] = {(start_c, start_r)}
        queue: deque[tuple[int, int, int]] = deque([(start_c, start_r, 0)])
        while queue:
            c, r, dist = queue.popleft()
            if dist > max_cells:
                continue
            test_x = c * self._cell + self._cell // 2
            test_y = r * self._cell + self._cell // 2
            if self.is_free_rect(cx=test_x, cy=test_y, w=label_w, h=label_h):
                return (test_x, test_y)
            for dc, dr in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nc, nr = c + dc, r + dr
                if (nc, nr) in seen:
                    continue
                if 0 <= nc < self._cols and 0 <= nr < self._rows:
                    seen.add((nc, nr))
                    queue.append((nc, nr, dist + 1))
        return None
