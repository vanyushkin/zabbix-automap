"""Calibrator Protocol + CALIBRATORS registry.

The Protocol is the surface every optimizer must satisfy; the registry
is a name-keyed lookup the CLI uses to resolve --strategy. Concrete
implementations register themselves at import time.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from typing import Protocol, runtime_checkable

from zabbix_automap.calibration.contracts import (
    CalibrationCandidate,
    CalibrationResult,
    WeightSearchSpace,
)
from zabbix_automap.contracts.scoring import ScoreWeights


@runtime_checkable
class Calibrator(Protocol):
    """Optimizer surface. ``budget`` = total number of objective_fn evaluations.

    ``objective_fn(weights)`` returns a fully-populated CalibrationCandidate
    whose ``objective_value`` is the calibration scalar to minimise.

    The optimizer returns a CalibrationResult whose ``top_candidates`` is
    the top-K (K = ``top_k``, default 5) sorted by ``objective_value`` ascending.
    Implementations are deterministic when ``rng`` is provided.
    """

    name: str

    def search(
        self,
        space: WeightSearchSpace,
        budget: int,
        objective_fn: Callable[[ScoreWeights], CalibrationCandidate],
        top_k: int = 5,
        rng: random.Random | None = None,
    ) -> CalibrationResult:
        """Run ``budget`` evaluations of ``objective_fn``; return top-K result."""


CALIBRATORS: dict[str, Calibrator] = {}


def register_calibrator(calibrator: Calibrator) -> None:
    """Register a Calibrator instance keyed by its ``name``. Raises on duplicate."""
    if calibrator.name in CALIBRATORS:
        raise ValueError(f"Calibrator {calibrator.name!r} already registered")
    CALIBRATORS[calibrator.name] = calibrator
