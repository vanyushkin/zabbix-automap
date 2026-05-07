"""Layout engines.

The new pipeline uses ``LayoutAlgorithm`` (Protocol) with ``AdaptiveLayoutAlgorithm``
as the default implementation. The legacy ``AdaptiveLayoutEngine`` (operating on
``models.HierarchyTree``) is kept alongside until Phase 8/9 cleanup completes the
pipeline switchover.
"""

from zabbix_automap.layout.adaptive import (
    ICON_SIZES,
    AdaptiveLayoutAlgorithm,
    AdaptiveLayoutEngine,
    AdaptiveResult,
    best_icon_size,
)
from zabbix_automap.layout.base import LayoutAlgorithm

__all__ = [
    # New API
    "LayoutAlgorithm",
    "AdaptiveLayoutAlgorithm",
    # Legacy API (still used by main.py and the legacy renderer)
    "AdaptiveLayoutEngine",
    "AdaptiveResult",
    "ICON_SIZES",
    "best_icon_size",
]
