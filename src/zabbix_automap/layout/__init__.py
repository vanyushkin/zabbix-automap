"""Layout engines.

Pipeline uses :class:`LayoutAlgorithm` (Protocol) with
:class:`AdaptiveLayoutAlgorithm` as the default implementation.
"""

from zabbix_automap.layout.adaptive import (
    ICON_SIZES,
    AdaptiveLayoutAlgorithm,
)
from zabbix_automap.layout.base import LayoutAlgorithm

__all__ = [
    "ICON_SIZES",
    "AdaptiveLayoutAlgorithm",
    "LayoutAlgorithm",
]
