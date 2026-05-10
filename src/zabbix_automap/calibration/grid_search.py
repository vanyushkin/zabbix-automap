"""Full-factorial grid sampler over WeightSearchSpace."""

from __future__ import annotations

import itertools
import math
import random
import time
from collections.abc import Callable
from dataclasses import dataclass

from zabbix_automap.calibration.base import register_calibrator
from zabbix_automap.calibration.contracts import (
    CalibrationCandidate,
    CalibrationResult,
    WeightSearchSpace,
)
from zabbix_automap.contracts.scoring import ScoreWeights

_LOG_SCALE_RATIO = 100.0


@dataclass
class GridSearchCalibrator:
    """Full-factorial grid over the 11 tuned axes. ``levels_per_axis`` per axis."""

    levels_per_axis: int = 3
    name: str = "grid"

    def search(
        self,
        space: WeightSearchSpace,
        budget: int,
        objective_fn: Callable[[ScoreWeights], CalibrationCandidate],
        top_k: int = 5,
        rng: random.Random | None = None,
    ) -> CalibrationResult:
        """Enumerate the full factorial grid; return top-K by objective_value ascending."""
        del rng  # GridSearch is deterministic; rng accepted for Protocol parity
        start = time.monotonic()
        grid_size = self.levels_per_axis**11
        if budget < grid_size:
            raise ValueError(
                f"GridSearchCalibrator: budget={budget} below grid size {grid_size} "
                f"({self.levels_per_axis} levels x 11 axes)"
            )

        axes_levels = (
            _axis_levels(space.crossings, self.levels_per_axis),
            _axis_levels(space.host_label_overlap, self.levels_per_axis),
            _axis_levels(space.aspect_penalty, self.levels_per_axis),
            _axis_levels(space.canvas_growth, self.levels_per_axis),
            _axis_levels(space.edge_overlap, self.levels_per_axis),
            _axis_levels(space.container_label_overlap, self.levels_per_axis),
            _axis_levels(space.container_border_cross, self.levels_per_axis),
            _axis_levels(space.cluster_aspect_penalty, self.levels_per_axis),
            _axis_levels(space.icon_label_overlap, self.levels_per_axis),
            _axis_levels(space.parent_fill_penalty, self.levels_per_axis),
            _axis_levels(space.link_label_overlap, self.levels_per_axis),
        )
        candidates: list[CalibrationCandidate] = []
        for combo in itertools.product(*axes_levels):
            weights = ScoreWeights(
                crossings=combo[0],
                host_label_overlap=combo[1],
                aspect_penalty=combo[2],
                canvas_growth=combo[3],
                edge_overlap=combo[4],
                container_label_overlap=combo[5],
                container_border_cross=combo[6],
                cluster_aspect_penalty=combo[7],
                icon_label_overlap=combo[8],
                parent_fill_penalty=combo[9],
                link_label_overlap=combo[10],
            )
            candidates.append(objective_fn(weights))
        candidates.sort(key=lambda c: c.objective_value)
        return CalibrationResult(
            top_candidates=tuple(candidates[: min(top_k, len(candidates))]),
            iteration_count=len(candidates),
            strategy=self.name,
            duration_seconds=time.monotonic() - start,
            space=space,
            validation_reports=(),
        )


def _axis_levels(bounds: tuple[float, float], n_levels: int) -> tuple[float, ...]:
    """Return ``n_levels`` evenly spaced grid points across ``bounds``."""
    lo, hi = bounds
    if n_levels == 1:
        return ((lo + hi) / 2.0,)
    if lo > 0 and hi / lo > _LOG_SCALE_RATIO:
        log_lo = math.log(lo)
        log_hi = math.log(hi)
        step = (log_hi - log_lo) / (n_levels - 1)
        return tuple(math.exp(log_lo + i * step) for i in range(n_levels))
    step = (hi - lo) / (n_levels - 1)
    return tuple(lo + i * step for i in range(n_levels))


register_calibrator(GridSearchCalibrator())
