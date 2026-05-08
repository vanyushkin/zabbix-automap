"""Lane-grid contracts: free channels reserved by Layout for EdgeRouter.

Populated by ``AdaptiveLayoutAlgorithm`` when ``lane_strategy='reserved'``,
read by ``LaneTrackStrategy`` to lay polylines through the channels.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class LaneSegment:
    """A single straight lane the router can place waypoints in.

    For ``axis='horizontal'``: ``(x, y)`` is the left endpoint of the
    centerline, ``length`` extends along +x. For ``axis='vertical'``:
    ``(x, y)`` is the top endpoint, ``length`` extends along +y.
    """

    axis: Literal["horizontal", "vertical"]
    x: int
    y: int
    length: int
    container_id: str


@dataclass(frozen=True)
class LaneGrid:
    """All lanes belonging to a single container.

    ``rows``: horizontal channels between rows of children.
    ``cols``: vertical channels between columns of children.
    ``outer``: perimeter channels (root container only) for cross-LCA links.
    """

    rows: tuple[LaneSegment, ...]
    cols: tuple[LaneSegment, ...]
    outer: tuple[LaneSegment, ...]
