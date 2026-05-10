"""Phase J1: gap_fill fallback creates waypoint at perpendicular offset.

Without J1, when gap_fill found no free area near link midpoint, it skipped
waypoint creation, falling back to Zabbix-rendered straight line with label
at midpoint. Multiple such fallbacks -> labels stack.

J1 ensures even fallback links get their own waypoint, with deterministic
perpendicular offset so different links don't share positions.
"""

from __future__ import annotations

import pytest

from zabbix_automap.contracts import (
    Geometry,
    LabelPlacement,
    TopologyLink,
)
from zabbix_automap.routing.gap_fill import _fallback_offset_position


def _make_link(source_id: str = "host:A", target_id: str = "host:B") -> TopologyLink:
    return TopologyLink(
        source_id=source_id,
        target_id=target_id,
        lca_node_id="root",
        in_metric=None,
        out_metric=None,
        label_placement=LabelPlacement.LINK_LINE,
        label_override="",
        applied_rules=[],
    )


def _make_geom(x: int, y: int, w: int = 24, h: int = 24) -> Geometry:
    return Geometry(x=x, y=y, width=w, height=h)


class TestFallbackOffsetPosition:
    def test_is_deterministic(self) -> None:
        """Same link + same geometry -> same offset on every call."""
        link = _make_link("host:1", "host:2")
        src = _make_geom(0, 0)
        tgt = _make_geom(100, 0)
        mid_x, mid_y = 50, 0

        pos_a = _fallback_offset_position(link, src, tgt, mid_x, mid_y)
        pos_b = _fallback_offset_position(link, src, tgt, mid_x, mid_y)

        assert pos_a == pos_b

    def test_different_links_get_different_offsets(self) -> None:
        """Two links with different IDs get different fallback positions."""
        src = _make_geom(0, 0)
        tgt = _make_geom(100, 0)
        mid_x, mid_y = 50, 0

        link_ab = _make_link("host:A", "host:B")
        link_cd = _make_link("host:C", "host:D")

        pos_ab = _fallback_offset_position(link_ab, src, tgt, mid_x, mid_y)
        pos_cd = _fallback_offset_position(link_cd, src, tgt, mid_x, mid_y)

        # Different source/target IDs must produce different offset positions
        assert pos_ab != pos_cd

    def test_offset_is_perpendicular_to_horizontal_link(self) -> None:
        """For a horizontal link (src at x=0, tgt at x=100), the fallback
        offset must be purely vertical (non-zero y-component, zero x-shift
        relative to midpoint)."""
        link = _make_link("host:1", "host:2")
        # Both nodes centred at y=12 (icon height=24 -> centre=12)
        # so dy=0, dx>0, perp vector is (0, +1) or (0, -1)
        src = _make_geom(x=0, y=0)
        tgt = _make_geom(x=100, y=0)
        mid_x, mid_y = 62, 12  # midpoint of centres

        wx, wy = _fallback_offset_position(link, src, tgt, mid_x, mid_y)

        # x must stay at mid_x (perpendicular to horizontal = vertical shift)
        assert wx == mid_x, f"expected x={mid_x}, got {wx}"
        # y must differ from mid_y
        assert wy != mid_y, "expected non-zero perpendicular offset"

    def test_offset_is_perpendicular_to_vertical_link(self) -> None:
        """For a vertical link (src at y=0, tgt at y=100), the fallback
        offset must be purely horizontal."""
        link = _make_link("host:V1", "host:V2")
        src = _make_geom(x=0, y=0)
        tgt = _make_geom(x=0, y=100)
        mid_x, mid_y = 12, 62

        wx, wy = _fallback_offset_position(link, src, tgt, mid_x, mid_y)

        # y must stay at mid_y
        assert wy == mid_y, f"expected y={mid_y}, got {wy}"
        # x must differ
        assert wx != mid_x, "expected non-zero perpendicular offset"

    def test_degenerate_link_returns_midpoint(self) -> None:
        """When src and tgt overlap (norm=0), return midpoint unchanged."""
        link = _make_link("host:X", "host:Y")
        same = _make_geom(x=100, y=200)
        mid_x, mid_y = 112, 212  # exact centre of the 24x24 icon

        wx, wy = _fallback_offset_position(link, same, same, mid_x, mid_y)

        assert (wx, wy) == (mid_x, mid_y)

    def test_offset_magnitude_is_bounded(self) -> None:
        """Fallback offset must be within ±60 px of midpoint (not too far
        from the link, not zero)."""
        link = _make_link("host:A", "host:B")
        src = _make_geom(x=0, y=0)
        tgt = _make_geom(x=200, y=0)
        mid_x, mid_y = 112, 12

        _, wy = _fallback_offset_position(link, src, tgt, mid_x, mid_y)

        # Distance from midpoint
        dist = abs(wy - mid_y)  # horizontal link => offset is vertical
        assert 1 <= dist <= 60, f"offset {dist} px out of expected range [1, 60]"

    @pytest.mark.parametrize(
        "src_xy,tgt_xy",
        [
            ((0, 0), (300, 300)),  # diagonal /
            ((300, 0), (0, 300)),  # diagonal \
            ((0, 50), (200, 50)),  # horizontal
            ((50, 0), (50, 200)),  # vertical
        ],
    )
    def test_offset_never_returns_midpoint_for_non_degenerate(
        self, src_xy: tuple[int, int], tgt_xy: tuple[int, int]
    ) -> None:
        """For well-separated src/tgt nodes the fallback position must differ
        from the midpoint (the offset is never exactly zero)."""
        link = _make_link("host:P", "host:Q")
        src = _make_geom(x=src_xy[0], y=src_xy[1])
        tgt = _make_geom(x=tgt_xy[0], y=tgt_xy[1])
        sx_centre = src.x + src.width // 2
        sy_centre = src.y + src.height // 2
        tx_centre = tgt.x + tgt.width // 2
        ty_centre = tgt.y + tgt.height // 2
        mid_x = (sx_centre + tx_centre) // 2
        mid_y = (sy_centre + ty_centre) // 2

        wx, wy = _fallback_offset_position(link, src, tgt, mid_x, mid_y)

        assert (wx, wy) != (mid_x, mid_y), (
            f"fallback returned exact midpoint for src={src_xy} tgt={tgt_xy}"
        )
