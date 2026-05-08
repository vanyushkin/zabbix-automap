from __future__ import annotations

import base64
import io
import struct

import pytest

from zabbix_automap.renderers._assets import (
    WAYPOINT_IMAGE_NAME,
    WAYPOINT_SIZES,
    waypoint_png_bytes,
)


def test_waypoint_image_name_constant() -> None:
    assert WAYPOINT_IMAGE_NAME == "Automap_Waypoint"


def test_waypoint_sizes_match_zabbix_default_icon_sizes() -> None:
    assert WAYPOINT_SIZES == (24, 48, 72, 96, 128)


@pytest.mark.parametrize("size", [24, 48, 72, 96, 128])
def test_png_starts_with_png_signature(size: int) -> None:
    data = waypoint_png_bytes(size)
    assert data.startswith(b"\x89PNG\r\n\x1a\n")


@pytest.mark.parametrize("size", [24, 48, 72, 96, 128])
def test_png_ihdr_declares_correct_dimensions(size: int) -> None:
    """PNG IHDR is bytes [16:24] = (width:4, height:4) big-endian."""
    data = waypoint_png_bytes(size)
    width, height = struct.unpack(">II", data[16:24])
    assert width == size
    assert height == size


def test_png_is_decodable_and_fully_transparent() -> None:
    """All pixels alpha=0 to keep waypoints invisible on the map."""
    pytest.importorskip("PIL")
    from PIL import Image  # local import — Pillow is dev-only via Playwright

    data = waypoint_png_bytes(24)
    img = Image.open(io.BytesIO(data))
    assert img.mode == "RGBA"
    assert img.size == (24, 24)
    raw = img.tobytes()
    alphas = raw[3::4]
    assert all(a == 0 for a in alphas)


def test_base64_encodes_without_error() -> None:
    """The bytes feed straight into image.create's `image` param via base64."""
    data = waypoint_png_bytes(48)
    encoded = base64.b64encode(data).decode("ascii")
    decoded = base64.b64decode(encoded)
    assert decoded == data
