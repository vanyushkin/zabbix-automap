"""Custom Zabbix image assets used by the renderer.

Generates fully-transparent PNGs for use as icon assets —
loaded into Zabbix via ``image.create`` when the renderer first runs.
Stdlib only (struct + zlib): we already vendor zero binary dependencies
for asset bytes, and Pillow is a dev-only Playwright dep.

Icons:
- ``Automap_Waypoint``: fully transparent (invisible waypoint marker)
- ``Automap_Proxy``: orange diamond
- ``Automap_RDP``: blue rounded rectangle
- ``Automap_Bastion``: gray lock (body + shackle)
"""

from __future__ import annotations

import struct
import zlib

WAYPOINT_IMAGE_NAME = "Automap_Waypoint"
WAYPOINT_SIZES: tuple[int, ...] = (24, 48, 72, 96, 128)

PROXY_IMAGE_NAME = "Automap_Proxy"
RDP_IMAGE_NAME = "Automap_RDP"
BASTION_IMAGE_NAME = "Automap_Bastion"
ROLE_ICON_SIZES: tuple[int, ...] = (24, 48, 72, 96, 128)


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    """Encode one PNG chunk: length:4 + type:4 + data + crc:4."""
    return (
        struct.pack(">I", len(data))
        + chunk_type
        + data
        + struct.pack(">I", zlib.crc32(chunk_type + data) & 0xFFFFFFFF)
    )


def _make_transparent_canvas(size: int) -> list[list[tuple[int, int, int, int]]]:
    """Return a 2D pixel grid of (R, G, B, A) tuples, fully transparent."""
    return [[(0, 0, 0, 0) for _ in range(size)] for _ in range(size)]


def _encode_canvas_png(pixels: list[list[tuple[int, int, int, int]]]) -> bytes:
    """Encode a 2D RGBA pixel grid into PNG bytes."""
    size = len(pixels)
    if size == 0:
        raise ValueError("pixel grid must be non-empty")

    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)

    raw = bytearray()
    for row in pixels:
        raw.append(0)  # filter type 0 (None)
        for r, g, b, a in row:
            raw.extend((r, g, b, a))

    idat = zlib.compress(bytes(raw), level=9)
    iend = b""
    return (
        signature
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", iend)
    )


def _inside_rounded_rect(
    x: int,
    y: int,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    r: int,
) -> bool:
    """Return True if (x, y) is inside a rounded rectangle."""
    if x0 + r <= x <= x1 - r:
        return True
    if y0 + r <= y <= y1 - r:
        return True
    for cx, cy in (
        (x0 + r, y0 + r),
        (x1 - r, y0 + r),
        (x0 + r, y1 - r),
        (x1 - r, y1 - r),
    ):
        if (x - cx) ** 2 + (y - cy) ** 2 <= r * r:
            return True
    return False


def waypoint_png_bytes(size: int) -> bytes:
    """Return raw PNG bytes for a fully-transparent square of ``size``x``size`` px.

    Format: 8-bit RGBA. Every pixel (0, 0, 0, 0). Filtered (filter=0 per
    scanline), zlib-compressed, single IDAT.
    """
    if size <= 0:
        raise ValueError(f"PNG size must be positive, got {size}")

    signature = b"\x89PNG\r\n\x1a\n"
    # IHDR: width:4 height:4 bit_depth:1=8 color_type:1=6 (RGBA)
    #       compression:1=0 filter:1=0 interlace:1=0
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    # Raw scanlines: each is `\x00` (filter None) + size*4 zero bytes (RGBA=0,0,0,0)
    raw = b"".join(b"\x00" + b"\x00" * (size * 4) for _ in range(size))
    idat = zlib.compress(raw, level=9)
    iend = b""
    return (
        signature
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", iend)
    )


def proxy_png_bytes(size: int) -> bytes:
    """Return raw PNG bytes for an orange diamond icon at ``size``x``size`` px.

    Diamond is centered with vertices at (cx, 0), (size-1, cy), (cx, size-1),
    (0, cy). Outline is a darker orange one-pixel-thick border.
    """
    if size <= 0:
        raise ValueError(f"PNG size must be positive, got {size}")
    pixels = _make_transparent_canvas(size)
    cx, cy = size // 2, size // 2
    half = size // 2 - 1  # leave 1px border so the diamond doesn't clip
    fill = (0xFF, 0x8C, 0x00, 0xFF)  # orange
    border = (0xCC, 0x70, 0x00, 0xFF)  # darker orange outline
    for y in range(size):
        for x in range(size):
            d = abs(x - cx) + abs(y - cy)
            if d < half:
                pixels[y][x] = fill
            elif d == half:
                pixels[y][x] = border
    return _encode_canvas_png(pixels)


def rdp_png_bytes(size: int) -> bytes:
    """Return raw PNG bytes for a blue rounded-rectangle icon at ``size``x``size`` px.

    Inner rectangle with rounded corners. Margin = max(2, size // 8).
    Corner radius = max(2, size // 6).
    """
    if size <= 0:
        raise ValueError(f"PNG size must be positive, got {size}")
    pixels = _make_transparent_canvas(size)
    margin = max(2, size // 8)
    radius = max(2, size // 6)
    x0, y0 = margin, margin
    x1, y1 = size - margin - 1, size - margin - 1
    fill = (0x33, 0x66, 0xCC, 0xFF)  # blue
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            if _inside_rounded_rect(x, y, x0, y0, x1, y1, radius):
                pixels[y][x] = fill
    return _encode_canvas_png(pixels)


def bastion_png_bytes(size: int) -> bytes:
    """Return raw PNG bytes for a gray lock icon at ``size``x``size`` px.

    Lock body is a filled gray rectangle in the lower half; shackle is a
    circular-arc outline above the body center.
    """
    if size <= 0:
        raise ValueError(f"PNG size must be positive, got {size}")
    pixels = _make_transparent_canvas(size)
    body_color = (0x66, 0x66, 0x66, 0xFF)
    shackle_color = (0x88, 0x88, 0x88, 0xFF)

    body_top = size // 2 - size // 6
    body_bottom = size - max(2, size // 8)
    body_left = max(2, size // 4)
    body_right = size - body_left - 1

    # body
    for y in range(body_top, body_bottom + 1):
        for x in range(body_left, body_right + 1):
            pixels[y][x] = body_color

    # shackle (circular arc above body — semicircle facing up)
    cx_s = size // 2
    cy_s = body_top
    r_outer = (body_right - body_left) // 2
    r_inner = max(1, r_outer - max(1, size // 16))
    for y in range(max(0, cy_s - r_outer), cy_s):
        for x in range(max(0, cx_s - r_outer), min(size, cx_s + r_outer + 1)):
            d2 = (x - cx_s) ** 2 + (y - cy_s) ** 2
            if r_inner * r_inner <= d2 <= r_outer * r_outer:
                pixels[y][x] = shackle_color

    return _encode_canvas_png(pixels)
