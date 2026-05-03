from __future__ import annotations

import logging
from dataclasses import dataclass

from zabbix_automap.config.schema import LayoutConfig, MapConfig
from zabbix_automap.layout.engine import compute_layout
from zabbix_automap.models import HierarchyTree

logger = logging.getLogger(__name__)

ICON_SIZES: list[int] = [24, 48, 64, 96, 128]


@dataclass
class AdaptiveResult:
    host_size: int
    scale: float
    map_width: int
    map_height: int
    overflow: bool
    min_safe_width: int = 0
    min_safe_height: int = 0


def best_icon_size(cell_px: float) -> int:
    """Return the largest icon size (px) that fits within cell_px pixels."""
    fitting = [s for s in ICON_SIZES if s <= cell_px]
    return max(fitting) if fitting else ICON_SIZES[0]


class AdaptiveLayoutEngine:
    pass
