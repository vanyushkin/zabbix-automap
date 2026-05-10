"""Unit tests for _segment_in_rect_pixels (H1: segment-length-inside-rect)."""

from zabbix_automap.contracts.layout import Geometry
from zabbix_automap.layout.scoring import _segment_in_rect_pixels


def _rect(x: int, y: int, w: int, h: int) -> Geometry:
    return Geometry(x=x, y=y, width=w, height=h)


def test_segment_fully_outside_returns_zero() -> None:
    assert _segment_in_rect_pixels((0, 0), (10, 10), _rect(20, 20, 10, 10)) == 0


def test_segment_fully_inside_returns_its_length() -> None:
    # Segment from (5, 5) to (15, 5) → length 10, fully inside rect (0,0,100,100)
    result = _segment_in_rect_pixels((5, 5), (15, 5), _rect(0, 0, 100, 100))
    assert result == 10


def test_segment_crossing_rect_returns_intersection_length() -> None:
    # Horizontal segment from (-5, 5) to (15, 5) crossing rect (0,0,10,10)
    # Inside portion: (0,5) to (10,5), length 10
    result = _segment_in_rect_pixels((-5, 5), (15, 5), _rect(0, 0, 10, 10))
    assert result == 10


def test_diagonal_through_wide_thin_rect_returns_segment_length() -> None:
    """Critical regression test for the bbox approximation bug.

    Diagonal segment from (0, 0) to (2400, 200) crossing a 2400x24 rect at top.
    Old bbox approximation: 288 * 24 = 6912 px^2.
    New segment-length: ~289 px.

    Computation:
      Slope dy/dx = 200/2400 = 0.0833. Inside rect (0, 0, 2400, 24):
      segment enters at t=0 (both endpoints start inside x range).
      Exits when y=24 → t = 24/200 = 0.12.
      Clipped Δx = 0.12 * 2400 = 288, Δy = 0.12 * 200 = 24.
      Length = sqrt(288^2 + 24^2) ≈ 289.
    """
    result = _segment_in_rect_pixels((0, 0), (2400, 200), _rect(0, 0, 2400, 24))
    # Old bbox would return 288 * 24 = 6912.
    # New length is ~289.
    assert 280 <= result <= 300


def test_pure_horizontal_inside_rect_returns_its_x_extent() -> None:
    # Horizontal segment (10, 5) to (50, 5) inside rect (0,0,100,100) → length 40
    assert _segment_in_rect_pixels((10, 5), (50, 5), _rect(0, 0, 100, 100)) == 40


def test_pure_vertical_inside_rect_returns_its_y_extent() -> None:
    assert _segment_in_rect_pixels((5, 10), (5, 50), _rect(0, 0, 100, 100)) == 40


def test_segment_touches_rect_corner_returns_zero_or_one() -> None:
    """Segment endpoint exactly at rect corner: edge case."""
    result = _segment_in_rect_pixels((10, 10), (10, 10), _rect(10, 10, 5, 5))
    # Zero-length segment — could return 0 or 1 (line treated as 1 px thick)
    assert result in (0, 1)


def test_segment_outside_on_one_side_returns_zero() -> None:
    # Segment entirely to the right of the rect
    assert _segment_in_rect_pixels((50, 5), (60, 5), _rect(0, 0, 10, 10)) == 0


def test_segment_outside_below_rect_returns_zero() -> None:
    # Segment entirely below the rect
    assert _segment_in_rect_pixels((5, 50), (5, 60), _rect(0, 0, 10, 10)) == 0


def test_diagonal_fully_inside_returns_full_length() -> None:
    # 3-4-5 triangle inside a large rect
    result = _segment_in_rect_pixels((0, 0), (3, 4), _rect(0, 0, 100, 100))
    assert result == 5


def test_segment_reversed_endpoints_same_result() -> None:
    # Reversing s and t should not change the result
    r = _rect(0, 0, 100, 100)
    a = _segment_in_rect_pixels((10, 5), (50, 5), r)
    b = _segment_in_rect_pixels((50, 5), (10, 5), r)
    assert a == b


def test_segment_exactly_on_rect_edge_returns_its_length() -> None:
    # Segment along the top edge of the rect
    result = _segment_in_rect_pixels((0, 0), (10, 0), _rect(0, 0, 10, 10))
    assert result == 10
