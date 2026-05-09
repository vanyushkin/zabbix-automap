"""Property-based tests for AStarRoutingStrategy._astar_path."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from zabbix_automap.routing._bitmap import ObstacleBitmap
from zabbix_automap.routing.astar import AStarRoutingStrategy

_CELL_COORD = st.integers(min_value=0, max_value=20)


@given(
    src_cx=_CELL_COORD,
    src_cy=_CELL_COORD,
    tgt_cx=_CELL_COORD,
    tgt_cy=_CELL_COORD,
)
@settings(max_examples=50, deadline=None)
def test_astar_path_endpoints_match_inputs(
    src_cx: int,
    src_cy: int,
    tgt_cx: int,
    tgt_cy: int,
) -> None:
    """When A* returns a polyline, first cell == src and last cell == tgt."""
    bitmap = ObstacleBitmap(canvas_w=200, canvas_h=200, cell_size=4)
    strategy = AStarRoutingStrategy()
    polyline = strategy._astar_path(bitmap, (src_cx, src_cy), (tgt_cx, tgt_cy))
    if polyline is None:
        return
    assert polyline[0] == (src_cx, src_cy)
    assert polyline[-1] == (tgt_cx, tgt_cy)


@given(
    src_cx=_CELL_COORD,
    src_cy=_CELL_COORD,
    tgt_cx=_CELL_COORD,
    tgt_cy=_CELL_COORD,
)
@settings(max_examples=50, deadline=None)
def test_astar_path_within_canvas(
    src_cx: int,
    src_cy: int,
    tgt_cx: int,
    tgt_cy: int,
) -> None:
    """All polyline cells are within the bitmap's grid extent."""
    canvas_w, canvas_h, cs = 200, 200, 4
    bitmap = ObstacleBitmap(canvas_w=canvas_w, canvas_h=canvas_h, cell_size=cs)
    max_cx = canvas_w // cs
    max_cy = canvas_h // cs
    strategy = AStarRoutingStrategy()
    polyline = strategy._astar_path(bitmap, (src_cx, src_cy), (tgt_cx, tgt_cy))
    if polyline is None:
        return
    for cx, cy in polyline:
        assert 0 <= cx <= max_cx, f"cell {(cx, cy)} out of horizontal bounds"
        assert 0 <= cy <= max_cy, f"cell {(cx, cy)} out of vertical bounds"


@given(
    src_cx=_CELL_COORD,
    src_cy=_CELL_COORD,
    tgt_cx=_CELL_COORD,
    tgt_cy=_CELL_COORD,
)
@settings(max_examples=20, deadline=None)
def test_astar_deterministic_on_same_input(
    src_cx: int,
    src_cy: int,
    tgt_cx: int,
    tgt_cy: int,
) -> None:
    """Running A* twice on identical input returns identical polyline."""
    bitmap = ObstacleBitmap(canvas_w=200, canvas_h=200, cell_size=4)
    strategy = AStarRoutingStrategy()
    p1 = strategy._astar_path(bitmap, (src_cx, src_cy), (tgt_cx, tgt_cy))
    p2 = strategy._astar_path(bitmap, (src_cx, src_cy), (tgt_cx, tgt_cy))
    assert p1 == p2
