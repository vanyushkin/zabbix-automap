"""Custom Zabbix image assets used by the renderer.

Generates a fully-transparent PNG for use as ``Automap_Waypoint`` icon —
loaded into Zabbix via ``image.create`` when the renderer first runs.
Stdlib only (struct + zlib): we already vendor zero binary dependencies
for asset bytes, and Pillow is a dev-only Playwright dep.
"""

from __future__ import annotations

import struct
import zlib

WAYPOINT_IMAGE_NAME = "Automap_Waypoint"
WAYPOINT_SIZES: tuple[int, ...] = (24, 48, 72, 96, 128)


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    """Encode one PNG chunk: length:4 + type:4 + data + crc:4."""
    return (
        struct.pack(">I", len(data))
        + chunk_type
        + data
        + struct.pack(">I", zlib.crc32(chunk_type + data) & 0xFFFFFFFF)
    )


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
