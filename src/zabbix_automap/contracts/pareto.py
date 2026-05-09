"""Pareto-aware scoring contracts.

`ObjectiveVector` decomposes the scalar `GeometryScorer` score into 4
semantic axes so cross-axis trade-offs are observable. The math identity
``objectives.total() == score`` holds by construction (the per-axis
formulas re-arrange the same weighted sum).

Lower is better on every axis. `dominates(a, b)` is the standard Pareto
relation: a dominates b iff a is no worse on every axis AND strictly
better on at least one.

`pareto_front(history)` returns the non-dominated subset of an iteration
history, preserving insertion order. Candidates with
``metrics.over_hard_cap=True`` are excluded from the front.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class ObjectiveVector:
    """4-axis decomposition of GeometryScorer's scalar score.

    Each axis is a weighted sum of related metrics; the sum of axes
    equals the scalar score by construction. NaN values are rejected
    defensively — they should never occur in practice.
    """

    link_clarity: float
    label_clarity: float
    container_respect: float
    canvas_fit: float

    def __post_init__(self) -> None:
        for name in ("link_clarity", "label_clarity", "container_respect", "canvas_fit"):
            value = getattr(self, name)
            if math.isnan(value):
                raise ValueError(f"ObjectiveVector.{name} is NaN; refusing to construct")

    def total(self) -> float:
        """Sum of all axes — equals the scalar GeometryScorer score by construction."""
        return self.link_clarity + self.label_clarity + self.container_respect + self.canvas_fit
