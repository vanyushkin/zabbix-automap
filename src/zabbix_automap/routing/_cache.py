"""Routing-decision cache.

Skips re-running A* on unchanged inputs by saving polylines keyed by a
SHA256 hash of: every leaf node's post-layout geometry, every link's
key fields, the strategy name, and the layout strategy parameters.

Cache files: ``~/.cache/zabbix-automap/waypoints/<hash>.json`` (default).
Override via ``ZABBIX_AUTOMAP_CACHE_DIR`` env var.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator
from pathlib import Path

from zabbix_automap.contracts import HierarchyNode, LayoutResult


def _cache_dir() -> Path:
    override = os.environ.get("ZABBIX_AUTOMAP_CACHE_DIR")
    if override:
        return Path(override)
    return Path.home() / ".cache" / "zabbix-automap" / "waypoints"


def _walk(node: HierarchyNode) -> Iterator[HierarchyNode]:
    yield node
    for child in node.children:
        yield from _walk(child)


def compute_routing_hash(
    layout: LayoutResult,
    *,
    strategy_name: str,
) -> str:
    """SHA256 of the inputs A* depends on: leaf geometries + link keys
    + strategy parameters. Same inputs → same hash → cache hit."""
    h = hashlib.sha256()
    h.update(strategy_name.encode())

    # Leaf geometries, sorted by node id for stability across runs
    leaves = sorted(
        (
            (n.id, n.geometry)
            for n in _walk(layout.tree.root)
            if n.geometry is not None and not n.children
        ),
        key=lambda t: t[0],
    )
    for nid, g in leaves:
        h.update(nid.encode())
        h.update(f"{int(g.x)}_{int(g.y)}_{int(g.width)}_{int(g.height)}".encode())

    # Links, sorted by (source_id, target_id) for stability
    for link in sorted(
        layout.tree.links,
        key=lambda link: (link.source_id, link.target_id),
    ):
        h.update(link.source_id.encode())
        h.update(link.target_id.encode())
        h.update((link.label_override or "").encode())
        h.update(str(link.label_placement).encode())

    # Layout-level inputs that affect A* — icon size, scale, canvas
    h.update(f"{layout.icon_size}_{layout.scale}".encode())
    h.update(f"{int(layout.canvas.width)}_{int(layout.canvas.height)}".encode())

    return h.hexdigest()


def load_polylines(routing_hash: str) -> dict[str, list[tuple[int, int]]] | None:
    """Return cached polylines for the hash, or None if not cached."""
    path = _cache_dir() / f"{routing_hash}.json"
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    return {key: [tuple(cell) for cell in cells] for key, cells in raw.items()}


def save_polylines(
    routing_hash: str,
    polylines: dict[str, list[tuple[int, int]]],
) -> None:
    """Persist polylines under the hash."""
    cdir = _cache_dir()
    cdir.mkdir(parents=True, exist_ok=True)
    path = cdir / f"{routing_hash}.json"
    serialised = {key: [list(cell) for cell in cells] for key, cells in polylines.items()}
    path.write_text(json.dumps(serialised), encoding="utf-8")
