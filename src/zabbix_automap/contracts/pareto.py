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
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from zabbix_automap.contracts.search import IterationCandidate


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


def dominates(a: ObjectiveVector, b: ObjectiveVector) -> bool:
    """Return True if ``a`` Pareto-dominates ``b``.

    ``a`` dominates ``b`` iff ``a`` is no worse on every axis AND strictly better on at least one.

    With ``inf`` on any axis of ``a``: ``a`` cannot dominate ``b`` if ``b`` is finite on that
    axis, because ``inf > finite``. ``inf == inf`` is treated as equal (no improvement).
    """
    a_axes = (a.link_clarity, a.label_clarity, a.container_respect, a.canvas_fit)
    b_axes = (b.link_clarity, b.label_clarity, b.container_respect, b.canvas_fit)
    no_worse_on_all = all(av <= bv for av, bv in zip(a_axes, b_axes, strict=True))
    if not no_worse_on_all:
        return False
    return any(av < bv for av, bv in zip(a_axes, b_axes, strict=True))


def pareto_front(
    candidates: Sequence[IterationCandidate],
) -> tuple[IterationCandidate, ...]:
    """Return the insertion-order-preserving non-dominated subset of *candidates*.

    Candidates with ``metrics.over_hard_cap=True`` are excluded before
    dominance is computed (their scalar score is ``math.inf`` and they
    would never be selected as winners anyway).
    """
    eligible = [c for c in candidates if not c.metrics.over_hard_cap]
    front: list[IterationCandidate] = []
    for cand in eligible:
        if any(
            dominates(other.objectives, cand.objectives)
            for other in eligible
            if other is not cand
        ):
            continue
        front.append(cand)
    return tuple(front)
