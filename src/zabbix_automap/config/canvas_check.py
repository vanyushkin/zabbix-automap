"""K2: heuristic canvas-size check for config-time warnings.

Estimates minimum-recommended canvas dimensions from TopologySpec primitives.
If any configured canvas is below the estimate, the pipeline emits a warning
at startup so the user knows BEFORE running into the runtime
"Map overflow: scale=0.xx" message produced by AdaptiveLayoutAlgorithm.

The heuristic is conservative (under-estimates rather than over-estimates)
to minimise false positives.  It does NOT run the actual layout pipeline.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Iterator

from zabbix_automap.config.app import AppConfig
from zabbix_automap.config.output import CanvasConfig
from zabbix_automap.config.topology_spec import TopologySpec

logger = logging.getLogger(__name__)

# Minimum canvas floors regardless of spec size.
_MIN_WIDTH = 800
_MIN_HEIGHT = 600

# Per-city base dimensions (px).
_CITY_WIDTH = 700
_CITY_BASE_HEIGHT = 500

# Each hypervisor subnet block adds this many extra px to per-city height.
_SUBNET_HEIGHT_PER_BLOCK = 120

# Extra margin added around the whole canvas layout (applies to both axes).
_CANVAS_MARGIN = 200


def _count_topology(spec: TopologySpec) -> tuple[int, int]:
    """Return ``(n_cities, total_subnet_blocks)`` from *spec*.

    *total_subnet_blocks* is the sum of ``subnet_count`` across all
    :class:`~zabbix_automap.contracts.primitives.HypervisorClusterPrimitive`
    blocks found anywhere in the spec.
    """
    all_cities = [city for client in spec.clients for city in client.cities]
    all_cities.extend(spec.shared)

    n_cities = len(all_cities)
    total_subnet_blocks = 0
    for city in all_cities:
        for block in city.blocks:
            if block.type == "hypervisor_cluster":
                sc = getattr(block, "subnet_count", 1) or 1
                total_subnet_blocks += sc

    return n_cities, total_subnet_blocks


def estimate_min_canvas(spec: TopologySpec | None) -> tuple[int, int]:
    """Heuristic minimum canvas ``(width, height)`` for a :class:`TopologySpec`.

    Walks ``clients`` (and ``shared``) to count cities and subnet blocks,
    then estimates a per-city footprint arranged in a roughly-square grid.

    Returns ``(800, 600)`` when *spec* is ``None`` or has no cities.
    """
    if spec is None:
        return _MIN_WIDTH, _MIN_HEIGHT

    n_cities, total_subnet_blocks = _count_topology(spec)
    if n_cities == 0:
        return _MIN_WIDTH, _MIN_HEIGHT

    # Average subnet-block depth per city drives city height.
    subnet_blocks_per_city = total_subnet_blocks / n_cities
    city_h = _CITY_BASE_HEIGHT + int(subnet_blocks_per_city * _SUBNET_HEIGHT_PER_BLOCK)

    # Grid assumed roughly square (1:1 aspect) for the default estimate.
    cols = max(1, math.isqrt(n_cities))
    rows = max(1, math.ceil(n_cities / cols))

    min_w = cols * _CITY_WIDTH + _CANVAS_MARGIN
    min_h = rows * city_h + _CANVAS_MARGIN

    return max(_MIN_WIDTH, min_w), max(_MIN_HEIGHT, min_h)


def _fits_canvas(
    canvas: CanvasConfig,
    n_cities: int,
    total_subnet_blocks: int,
) -> bool:
    """Return ``True`` when *canvas* is large enough for the topology.

    Grid columns are chosen to match the canvas aspect ratio, so wide canvases
    avoid false-positive height warnings.  Both the width and height of the
    resulting grid must fit within the canvas dimensions.
    """
    if n_cities == 0:
        return True

    avg_subnet_blocks = total_subnet_blocks / n_cities
    city_h = _CITY_BASE_HEIGHT + int(avg_subnet_blocks * _SUBNET_HEIGHT_PER_BLOCK)
    aspect = canvas.width / canvas.height

    # Choose cols to best match the canvas aspect ratio, clamped to [1, n_cities].
    # Derived by setting grid_aspect == canvas_aspect:
    #   (cols * city_w) / (rows * city_h) = aspect  where rows = n / cols
    #   → cols² = aspect * n * city_h / city_w
    cols_from_aspect = max(1, round(math.sqrt(aspect * n_cities * city_h / _CITY_WIDTH)))
    cols = max(1, min(n_cities, cols_from_aspect))
    rows = max(1, math.ceil(n_cities / cols))

    needed_w = cols * _CITY_WIDTH + _CANVAS_MARGIN
    needed_h = rows * city_h + _CANVAS_MARGIN

    return canvas.width >= needed_w and canvas.height >= needed_h


def iter_canvases(cfg: AppConfig) -> Iterator[tuple[CanvasConfig, str]]:
    """Yield ``(canvas, label)`` for every canvas configured in *cfg*.

    Covers:

    * The global default canvas (``output.layout_search.canvas``).
    * Per-scope inline canvas overrides (``output.per_scope_layout_search``).
    * Per-variant canvases inside multi-variant scopes.
    """
    # Global default.
    yield cfg.output.layout_search.canvas, "default"

    # Per-scope overrides.
    for scope_name, per_scope in cfg.output.per_scope_layout_search.items():
        if per_scope.variants:
            # Multi-variant form: each variant has its own canvas.
            for variant in per_scope.variants:
                yield variant.canvas, f"{scope_name}/{variant.name}"
        elif per_scope.canvas is not None:
            # Inline single-variant form with explicit canvas override.
            yield per_scope.canvas, scope_name


def check_canvas_sizes(cfg: AppConfig) -> list[str]:
    """Return warning strings for every canvas that looks too small for the spec.

    The check is aspect-ratio-aware: wide canvases pack cities into more
    columns, so a canvas at 3440×1440 can pass where 1920×1080 fails.

    Returns an empty list when ``topology_spec`` is absent or every configured
    canvas meets the estimated minimum.  Does NOT emit log calls — callers
    choose how to surface the result.
    """
    spec = cfg.topology_spec
    if spec is None:
        return []

    n_cities, total_subnet_blocks = _count_topology(spec)
    if n_cities == 0:
        return []

    # Minimum estimate (square grid) for the warning message.
    min_w, min_h = estimate_min_canvas(spec)

    warnings: list[str] = []
    for canvas, label in iter_canvases(cfg):
        if not _fits_canvas(canvas, n_cities, total_subnet_blocks):
            warnings.append(
                f"canvas '{label}' ({canvas.width}x{canvas.height}) may be too small "
                f"for the topology — recommended minimum ~{min_w}x{min_h} "
                f"(estimated from host/city counts in topology_spec)"
            )

    return warnings
