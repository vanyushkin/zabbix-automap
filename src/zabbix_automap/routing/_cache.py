"""Routing-decision cache.

Skips re-running A* on unchanged inputs by saving polylines keyed by a
SHA256 hash of: every leaf node's post-layout geometry, every link's
key fields, and a stable signature of the routing strategy that includes
its name plus all of its ``@dataclass`` fields except ``use_cache``
(which is an opt-in flag, not a routing parameter — toggling it must
not change the cache key).

Cache files: ``~/.cache/zabbix-automap/waypoints/<hash>.json`` (default).
Override via ``ZABBIX_AUTOMAP_CACHE_DIR`` env var.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from zabbix_automap.contracts import HierarchyNode, LayoutResult

if TYPE_CHECKING:
    # TYPE_CHECKING-guarded to avoid a runtime import cycle if
    # ``routing/base.py`` ever grows a dependency on this module.
    # ``_strategy_signature`` only uses ``dataclasses`` reflection at
    # runtime, so the Protocol is needed for type-checking only.
    from zabbix_automap.routing.base import EdgeRouter

# Strategy fields whose value must NOT influence the cache key.
# ``use_cache`` is an opt-in flag for the cache itself; folding it into
# the key would mean enabling/disabling the cache produces different
# keys, which is bizarre and breaks cache reuse across runs that just
# toggle the flag.
#
# Centralized opt-out: if more non-functional knobs accrue, consider
# moving to per-field ``field(metadata={"non_functional": True})``.
_NON_FUNCTIONAL_FIELDS: frozenset[str] = frozenset({"use_cache"})


def _cache_dir() -> Path:
    override = os.environ.get("ZABBIX_AUTOMAP_CACHE_DIR")
    if override:
        return Path(override)
    return Path.home() / ".cache" / "zabbix-automap" / "waypoints"


def _walk(node: HierarchyNode) -> Iterator[HierarchyNode]:
    yield node
    for child in node.children:
        yield from _walk(child)


def _strategy_signature(strategy: EdgeRouter) -> tuple[tuple[str, object], ...]:
    """Stable representation of a strategy's @dataclass fields for cache keying.

    Excludes ``_NON_FUNCTIONAL_FIELDS`` (e.g. ``use_cache``). For
    non-dataclass strategies, falls back to the class name only — there
    are no per-instance routing parameters to fold in.

    Note: ``dataclasses.is_dataclass`` and ``dataclasses.fields`` work
    on any object regardless of Protocol membership. The ``EdgeRouter``
    annotation is purely for type-checking; runtime behavior is
    unchanged.
    """
    items: list[tuple[str, object]] = [("__class__", type(strategy).__name__)]
    # ``obj: object = strategy`` widens the type so mypy doesn't
    # consider ``EdgeRouter & DataclassInstance`` empty (``Never``)
    # and mark the dataclass branch unreachable. ``EdgeRouter`` is a
    # Protocol, ``DataclassInstance`` is structurally orthogonal —
    # any concrete strategy can satisfy both, but mypy can't infer
    # that intersection.
    obj: object = strategy
    if dataclasses.is_dataclass(obj):
        for f in dataclasses.fields(obj):
            if f.name in _NON_FUNCTIONAL_FIELDS:
                continue
            items.append((f.name, getattr(obj, f.name)))
    return tuple(items)


def compute_routing_hash(
    layout: LayoutResult,
    *,
    strategy: EdgeRouter,
) -> str:
    """SHA256 of the inputs A* depends on: leaf geometries + link keys
    + strategy signature (class name + ``@dataclass`` fields except
    ``use_cache``). Same inputs → same hash → cache hit."""
    h = hashlib.sha256()

    # Strategy signature: class name + all @dataclass fields except
    # opt-in flags like use_cache. JSON-encoded with default=repr so
    # arbitrary primitives (int/float/str/bool/None) are stable and
    # exotic types fall back to a deterministic repr().
    sig = _strategy_signature(strategy)
    # ``default=repr`` is safe today because all strategy fields are
    # primitives. If a future strategy adds a field with a non-primitive
    # default (e.g. a list, dict, or custom object), repr() may include
    # memory addresses and produce non-deterministic cache keys.
    # ``sort_keys=False`` is intentional: the signature is already an
    # ordered tuple in dataclass declaration order; reordering fields
    # invalidates caches by design.
    h.update(json.dumps(sig, sort_keys=False, default=repr).encode())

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
