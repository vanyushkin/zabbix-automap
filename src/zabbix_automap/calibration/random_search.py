"""Random-sampling calibrator. Uniform within bounds; log-uniform for wide ranges."""

from __future__ import annotations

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

_LOG_SCALE_RATIO = 100.0  # max/min ratio above which we sample in log space


@dataclass
class RandomSearchCalibrator:
    """Uniform random sampler over WeightSearchSpace. Auto log-scale on wide ranges."""

    name: str = "random"

    def search(
        self,
        space: WeightSearchSpace,
        budget: int,
        objective_fn: Callable[[ScoreWeights], CalibrationCandidate],
        top_k: int = 5,
        rng: random.Random | None = None,
    ) -> CalibrationResult:
        """Sample ``budget`` random points; return top-K by objective_value ascending."""
        rng = rng if rng is not None else random.Random()
        start = time.monotonic()
        candidates: list[CalibrationCandidate] = []
        for _ in range(budget):
            weights = _sample(space, rng)
            candidates.append(objective_fn(weights))
        candidates.sort(key=lambda c: c.objective_value)
        return CalibrationResult(
            top_candidates=tuple(candidates[: min(top_k, budget)]),
            iteration_count=budget,
            strategy=self.name,
            duration_seconds=time.monotonic() - start,
            space=space,
            validation_reports=(),
        )


def _sample(space: WeightSearchSpace, rng: random.Random) -> ScoreWeights:
    """Return a ScoreWeights with each tuned axis sampled within its bounds."""
    return ScoreWeights(
        crossings=_sample_axis(space.crossings, rng),
        host_label_overlap=_sample_axis(space.host_label_overlap, rng),
        link_label_overlap=_sample_axis(space.link_label_overlap, rng),
        aspect_penalty=_sample_axis(space.aspect_penalty, rng),
        canvas_growth=_sample_axis(space.canvas_growth, rng),
        edge_overlap=_sample_axis(space.edge_overlap, rng),
        container_label_overlap=_sample_axis(space.container_label_overlap, rng),
        container_border_cross=_sample_axis(space.container_border_cross, rng),
        cluster_aspect_penalty=_sample_axis(space.cluster_aspect_penalty, rng),
        icon_label_overlap=_sample_axis(space.icon_label_overlap, rng),
        parent_fill_penalty=_sample_axis(space.parent_fill_penalty, rng),
    )


def _sample_axis(bounds: tuple[float, float], rng: random.Random) -> float:
    """Sample one axis. Auto log-uniform on ranges spanning > 100x."""
    lo, hi = bounds
    if lo > 0 and hi / lo > _LOG_SCALE_RATIO:
        return math.exp(rng.uniform(math.log(lo), math.log(hi)))
    return rng.uniform(lo, hi)


register_calibrator(RandomSearchCalibrator())
