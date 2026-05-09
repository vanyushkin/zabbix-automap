"""Pure grid-coordinate helpers used by A* routing.

No state, no I/O — just arithmetic on integer cell coordinates.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GridCoord:
    """Integer cell coordinates ``(cx, cy)`` in the routing grid."""

    cx: int
    cy: int


def pixel_to_cell(px: int, py: int, *, cell_size: int) -> GridCoord:
    """Floor pixel coords into the integer cell coord that contains them."""
    return GridCoord(cx=px // cell_size, cy=py // cell_size)


def cell_center_px(cell: GridCoord, *, cell_size: int) -> tuple[int, int]:
    """Pixel midpoint of a cell."""
    return (
        cell.cx * cell_size + cell_size // 2,
        cell.cy * cell_size + cell_size // 2,
    )


def neighbors_4(cell: GridCoord) -> tuple[GridCoord, ...]:
    """4-connected neighbors (no diagonals)."""
    return (
        GridCoord(cell.cx - 1, cell.cy),
        GridCoord(cell.cx + 1, cell.cy),
        GridCoord(cell.cx, cell.cy - 1),
        GridCoord(cell.cx, cell.cy + 1),
    )


def is_bend(
    prev_dir: tuple[int, int] | None,
    this_dir: tuple[int, int],
) -> bool:
    """True when this step turns 90° relative to the previous step.

    A 180° reversal is not a bend for cost purposes — it is logically
    impossible on a 4-connected grid without revisiting a cell, but is
    explicitly defined here so the helper is total.
    """
    if prev_dir is None:
        return False
    if prev_dir == this_dir:
        return False
    # 180° reversal: same axis, opposite sign — not a bend for cost purposes
    return not (prev_dir[0] == -this_dir[0] and prev_dir[1] == -this_dir[1])
