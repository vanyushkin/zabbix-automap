from __future__ import annotations

import base64
import io
import struct
from collections.abc import Callable

import pytest

from zabbix_automap.renderers._assets import (
    BASTION_IMAGE_NAME,
    PROXY_IMAGE_NAME,
    RDP_IMAGE_NAME,
    ROLE_ICON_SIZES,
    WAYPOINT_IMAGE_NAME,
    WAYPOINT_SIZES,
    bastion_png_bytes,
    proxy_png_bytes,
    rdp_png_bytes,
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


# ---------------------------------------------------------------------------
# Role icon constants
# ---------------------------------------------------------------------------


def test_role_icon_constants() -> None:
    assert PROXY_IMAGE_NAME == "Automap_Proxy"
    assert RDP_IMAGE_NAME == "Automap_RDP"
    assert BASTION_IMAGE_NAME == "Automap_Bastion"
    assert ROLE_ICON_SIZES == (24, 48, 72, 96, 128)


def test_waypoint_image_constants_unchanged() -> None:
    """Pre-existing constants should still be present and unmodified."""
    assert WAYPOINT_IMAGE_NAME == "Automap_Waypoint"
    assert WAYPOINT_SIZES == (24, 48, 72, 96, 128)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _png_dimensions(png: bytes) -> tuple[int, int]:
    """Extract (width, height) from a PNG IHDR chunk."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    width = struct.unpack(">I", png[16:20])[0]
    height = struct.unpack(">I", png[20:24])[0]
    return width, height


# ---------------------------------------------------------------------------
# proxy_png_bytes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("size", ROLE_ICON_SIZES)
def test_proxy_png_renders_at_all_sizes(size: int) -> None:
    png = proxy_png_bytes(size)
    assert _png_dimensions(png) == (size, size)


def test_proxy_png_has_diamond_at_center() -> None:
    """A 48px proxy icon should be larger than a fully-transparent PNG of the same size."""
    from zabbix_automap.renderers._assets import waypoint_png_bytes

    transparent = waypoint_png_bytes(48)
    png = proxy_png_bytes(48)
    assert len(png) > len(transparent), "proxy PNG seems empty (no shape rendered)"


@pytest.mark.parametrize("generator", [proxy_png_bytes, rdp_png_bytes, bastion_png_bytes])
def test_role_icon_rejects_zero_size(generator: Callable[[int], bytes]) -> None:
    with pytest.raises(ValueError, match="size must be positive"):
        generator(0)


@pytest.mark.parametrize("generator", [proxy_png_bytes, rdp_png_bytes, bastion_png_bytes])
def test_role_icon_rejects_negative_size(generator: Callable[[int], bytes]) -> None:
    with pytest.raises(ValueError, match="size must be positive"):
        generator(-1)


# ---------------------------------------------------------------------------
# rdp_png_bytes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("size", ROLE_ICON_SIZES)
def test_rdp_png_renders_at_all_sizes(size: int) -> None:
    png = rdp_png_bytes(size)
    assert _png_dimensions(png) == (size, size)


def test_rdp_png_has_filled_rect_at_center() -> None:
    """A 48px RDP icon should be larger than a fully-transparent PNG of the same size."""
    from zabbix_automap.renderers._assets import waypoint_png_bytes

    transparent = waypoint_png_bytes(48)
    png = rdp_png_bytes(48)
    assert len(png) > len(transparent), "rdp PNG seems empty (no shape rendered)"


# ---------------------------------------------------------------------------
# bastion_png_bytes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("size", ROLE_ICON_SIZES)
def test_bastion_png_renders_at_all_sizes(size: int) -> None:
    png = bastion_png_bytes(size)
    assert _png_dimensions(png) == (size, size)


def test_bastion_png_has_shape() -> None:
    """A 48px bastion icon should be larger than a fully-transparent PNG of the same size."""
    from zabbix_automap.renderers._assets import waypoint_png_bytes

    transparent = waypoint_png_bytes(48)
    png = bastion_png_bytes(48)
    assert len(png) > len(transparent), "bastion PNG seems empty (no shape rendered)"
