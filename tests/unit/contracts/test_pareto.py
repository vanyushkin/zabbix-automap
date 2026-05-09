"""Tests for ObjectiveVector and dominates."""

from __future__ import annotations

import math
from dataclasses import FrozenInstanceError

import pytest

from zabbix_automap.contracts.pareto import ObjectiveVector


def test_objective_vector_total_sums_axes() -> None:
    vec = ObjectiveVector(
        link_clarity=10.0,
        label_clarity=20.0,
        container_respect=30.0,
        canvas_fit=40.0,
    )
    assert vec.total() == 100.0


def test_objective_vector_total_with_inf_axis() -> None:
    vec = ObjectiveVector(
        link_clarity=10.0,
        label_clarity=20.0,
        container_respect=30.0,
        canvas_fit=math.inf,
    )
    assert vec.total() == math.inf


def test_objective_vector_zero() -> None:
    vec = ObjectiveVector(0.0, 0.0, 0.0, 0.0)
    assert vec.total() == 0.0


def test_objective_vector_rejects_nan_link_clarity() -> None:
    with pytest.raises(ValueError, match="NaN"):
        ObjectiveVector(
            link_clarity=math.nan,
            label_clarity=0.0,
            container_respect=0.0,
            canvas_fit=0.0,
        )


def test_objective_vector_rejects_nan_label_clarity() -> None:
    with pytest.raises(ValueError, match="NaN"):
        ObjectiveVector(0.0, math.nan, 0.0, 0.0)


def test_objective_vector_rejects_nan_container_respect() -> None:
    with pytest.raises(ValueError, match="NaN"):
        ObjectiveVector(0.0, 0.0, math.nan, 0.0)


def test_objective_vector_rejects_nan_canvas_fit() -> None:
    with pytest.raises(ValueError, match="NaN"):
        ObjectiveVector(0.0, 0.0, 0.0, math.nan)


def test_objective_vector_is_frozen() -> None:
    vec = ObjectiveVector(1.0, 2.0, 3.0, 4.0)
    with pytest.raises(FrozenInstanceError):
        vec.link_clarity = 99.0  # type: ignore[misc]
