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
    def compute(
        self,
        tree: HierarchyTree,
        layout_cfg: LayoutConfig,
        map_cfg: MapConfig,
    ) -> AdaptiveResult:
        if map_cfg.auto_size:
            return self._mode_b(tree, layout_cfg)
        return self._mode_a(tree, layout_cfg, map_cfg)

    def _mode_b(self, tree: HierarchyTree, layout_cfg: LayoutConfig) -> AdaptiveResult:
        compute_layout(tree, layout_cfg)
        return AdaptiveResult(
            host_size=layout_cfg.host_size,
            scale=1.0,
            map_width=tree.root.width,
            map_height=tree.root.height,
            overflow=False,
        )

    def _mode_a(
        self,
        tree: HierarchyTree,
        layout_cfg: LayoutConfig,
        map_cfg: MapConfig,
    ) -> AdaptiveResult:
        map_w, map_h = map_cfg.width, map_cfg.height
        padding = layout_cfg.padding

        for icon_size in reversed(ICON_SIZES):
            sized_cfg = layout_cfg.model_copy(update={"host_size": icon_size})
            compute_layout(tree, sized_cfg)
            scale = min(map_w / tree.root.width, map_h / tree.root.height)
            threshold = icon_size / (icon_size + padding)
            if scale >= threshold:
                return AdaptiveResult(
                    host_size=icon_size,
                    scale=scale,
                    map_width=map_w,
                    map_height=map_h,
                    overflow=False,
                )

        # Overflow: last loop iteration left tree laid out at 24px.
        min_w, min_h = tree.root.width, tree.root.height
        scale_at_24 = min(map_w / min_w, map_h / min_h)
        logger.warning(
            "Map overflow: scale=%.2f with 24px icons — icons will overlap. "
            "Min safe canvas: %dx%d. Set map.auto_size: true or increase "
            "map.width/map.height.",
            scale_at_24,
            min_w,
            min_h,
        )
        return AdaptiveResult(
            host_size=24,
            scale=scale_at_24,
            map_width=map_w,
            map_height=map_h,
            overflow=True,
            min_safe_width=min_w,
            min_safe_height=min_h,
        )
