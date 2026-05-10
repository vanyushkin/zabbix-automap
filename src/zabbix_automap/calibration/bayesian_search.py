"""Bayesian (Gaussian Process) calibrator backed by scikit-optimize."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass

from skopt import Optimizer
from skopt.space import Real

from zabbix_automap.calibration.base import register_calibrator
from zabbix_automap.calibration.contracts import (
    CalibrationCandidate,
    CalibrationResult,
    WeightSearchSpace,
)
from zabbix_automap.contracts.scoring import ScoreWeights

_LOG_SCALE_RATIO = 100.0
_DEFAULT_INITIAL_POINTS = 4


@dataclass
class BayesianSearchCalibrator:
    """Gaussian-process Bayesian optimizer over WeightSearchSpace."""

    name: str = "bayesian"
    n_initial_points: int = _DEFAULT_INITIAL_POINTS

    def search(
        self,
        space: WeightSearchSpace,
        budget: int,
        objective_fn: Callable[[ScoreWeights], CalibrationCandidate],
        top_k: int = 5,
        rng: random.Random | None = None,
    ) -> CalibrationResult:
        """Run Bayesian optimization for ``budget`` iterations; return top-K."""
        start = time.monotonic()
        seed = _seed_from_rng(rng)
        skopt_space = _to_skopt_space(space)
        optimizer = Optimizer(
            dimensions=skopt_space,
            base_estimator="GP",
            acq_func="EI",
            n_initial_points=min(self.n_initial_points, budget),
            random_state=seed,
        )
        candidates: list[CalibrationCandidate] = []
        for _ in range(budget):
            point = optimizer.ask()
            weights = ScoreWeights(
                crossings=point[0],
                host_label_overlap=point[1],
                aspect_penalty=point[2],
                canvas_growth=point[3],
                edge_overlap=point[4],
                container_label_overlap=point[5],
                container_border_cross=point[6],
                cluster_aspect_penalty=point[7],
                icon_label_overlap=point[8],
                parent_fill_penalty=point[9],
                link_label_overlap=point[10],
            )
            cand = objective_fn(weights)
            candidates.append(cand)
            optimizer.tell(point, cand.objective_value)
        candidates.sort(key=lambda c: c.objective_value)
        return CalibrationResult(
            top_candidates=tuple(candidates[: min(top_k, len(candidates))]),
            iteration_count=budget,
            strategy=self.name,
            duration_seconds=time.monotonic() - start,
            space=space,
            validation_reports=(),
        )


def _seed_from_rng(rng: random.Random | None) -> int:
    """Derive a deterministic int seed for skopt from the rng."""
    if rng is None:
        return 0
    return rng.randint(0, 2**31 - 1)


def _to_skopt_space(space: WeightSearchSpace) -> list[Real]:
    """Map WeightSearchSpace's 11 axes onto skopt Real dimensions; auto log-prior."""
    return [
        _to_real(space.crossings, "crossings"),
        _to_real(space.host_label_overlap, "host_label_overlap"),
        _to_real(space.aspect_penalty, "aspect_penalty"),
        _to_real(space.canvas_growth, "canvas_growth"),
        _to_real(space.edge_overlap, "edge_overlap"),
        _to_real(space.container_label_overlap, "container_label_overlap"),
        _to_real(space.container_border_cross, "container_border_cross"),
        _to_real(space.cluster_aspect_penalty, "cluster_aspect_penalty"),
        _to_real(space.icon_label_overlap, "icon_label_overlap"),
        _to_real(space.parent_fill_penalty, "parent_fill_penalty"),
        _to_real(space.link_label_overlap, "link_label_overlap"),
    ]


def _to_real(bounds: tuple[float, float], name: str) -> Real:
    """Construct a skopt Real dimension; pick log-uniform vs uniform prior automatically."""
    lo, hi = bounds
    prior = "log-uniform" if (lo > 0 and hi / lo > _LOG_SCALE_RATIO) else "uniform"
    return Real(lo, hi, prior=prior, name=name)


register_calibrator(BayesianSearchCalibrator())
