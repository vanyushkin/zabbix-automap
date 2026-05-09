"""Contracts shared by GeometryScorer + ScoringGeometryBuilder + LayoutSearchStrategy."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from zabbix_automap.contracts.layout import Geometry


@dataclass(frozen=True)
class CanvasTarget:
    """User-facing canvas target. `aspect_ratio` is derived, never stored."""

    width: int = 1920
    height: int = 1080
    aspect_tolerance: float = 0.3

    @property
    def aspect_ratio(self) -> float:
        return self.width / self.height


@dataclass(frozen=True)
class LabelBox:
    rect: Geometry
    kind: Literal["host_label", "container_label", "link_label", "waypoint_metric"]
    owner_id: str


@dataclass(frozen=True)
class ScoringGeometry:
    """Materialised geometry used by GeometryScorer.

    `canvas_width` / `canvas_height` are the LayoutResult.canvas dimensions
    (post-routing). `polylines` are the routed link paths in absolute
    coordinates.
    """

    icon_rects: tuple[Geometry, ...]
    label_rects: tuple[LabelBox, ...]
    polylines: tuple[tuple[tuple[int, int], ...], ...]
    canvas_width: int
    canvas_height: int

    @property
    def area(self) -> int:
        return self.canvas_width * self.canvas_height

    @property
    def aspect(self) -> float:
        return self.canvas_width / self.canvas_height if self.canvas_height else 0.0


@dataclass(frozen=True)
class ScoreWeights:
    crossings: float = 1000.0
    label_overlap: float = 1.0
    aspect_penalty: float = 4000.0
    canvas_growth: float = 5000.0
    canvas_growth_budget: float = 0.30
    canvas_hard_cap: float = 0.60


@dataclass(frozen=True)
class Metrics:
    """Per-iteration scoring metrics.

    ``canvas_growth_ratio`` is the candidate canvas area divided by the
    *target* canvas area (``CanvasTarget.width * height``). A value of
    1.0 means the candidate matches the target; >1.0 means it exceeds
    the target (and is penalised once it goes past
    ``ScoreWeights.canvas_growth_budget``).
    """

    crossings: int
    label_overlap_px: int
    canvas_aspect: float
    aspect_deviation: float
    canvas_growth_ratio: float
    over_hard_cap: bool = False
