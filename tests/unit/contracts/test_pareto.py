"""Tests for ObjectiveVector and dominates."""

from __future__ import annotations

import math
from dataclasses import FrozenInstanceError

import pytest

from zabbix_automap.contracts import IterationCandidate
from zabbix_automap.contracts.layout import Geometry, LayoutResult
from zabbix_automap.contracts.pareto import ObjectiveVector, dominates
from zabbix_automap.contracts.scoring import Metrics
from zabbix_automap.contracts.topology import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    TopologyTree,
)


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


def _vec(a: float = 0.0, b: float = 0.0, c: float = 0.0, d: float = 0.0) -> ObjectiveVector:
    return ObjectiveVector(a, b, c, d)


def test_dominates_strict_better_all_axes() -> None:
    lhs = _vec(1, 1, 1, 1)
    rhs = _vec(2, 2, 2, 2)
    assert dominates(lhs, rhs) is True
    assert dominates(rhs, lhs) is False


def test_dominates_equal_vectors_neither_dominates() -> None:
    lhs = _vec(5, 5, 5, 5)
    rhs = _vec(5, 5, 5, 5)
    assert dominates(lhs, rhs) is False
    assert dominates(rhs, lhs) is False


def test_dominates_equal_on_three_strict_better_on_one() -> None:
    lhs = _vec(0, 5, 5, 5)
    rhs = _vec(1, 5, 5, 5)
    assert dominates(lhs, rhs) is True
    assert dominates(rhs, lhs) is False


def test_dominates_equal_on_three_strict_worse_on_one() -> None:
    lhs = _vec(2, 5, 5, 5)
    rhs = _vec(1, 5, 5, 5)
    assert dominates(lhs, rhs) is False
    assert dominates(rhs, lhs) is True


def test_dominates_better_on_one_worse_on_other_neither_dominates() -> None:
    lhs = _vec(0, 10, 0, 0)
    rhs = _vec(10, 0, 0, 0)
    assert dominates(lhs, rhs) is False
    assert dominates(rhs, lhs) is False


def test_dominates_inf_axis_never_dominates_finite() -> None:
    finite = _vec(1, 1, 1, 1)
    has_inf = _vec(1, 1, 1, math.inf)
    assert dominates(has_inf, finite) is False
    assert dominates(finite, has_inf) is True


def test_iteration_candidate_carries_objective_vector() -> None:
    """IterationCandidate must accept an objectives field of type ObjectiveVector."""
    root = HierarchyNode(
        id="root",
        label="",
        node_type=NodeType.CONTAINER,
        children=[],
        metadata=NodeMetadata(),
    )
    tree = TopologyTree(root=root, links=[])
    canvas = Geometry(x=0, y=0, width=1920, height=1080)
    layout = LayoutResult(tree=tree, canvas=canvas, icon_size=64, scale=1.0)
    metrics = Metrics(
        crossings=0,
        host_label_overlap_px=0,
        link_label_overlap_px=0,
        canvas_aspect=1.78,
        aspect_deviation=0.0,
        canvas_growth_ratio=1.0,
    )
    objectives = ObjectiveVector(0.0, 0.0, 0.0, 0.0)
    cand = IterationCandidate(
        layout=layout,
        layout_params=(("k", "v"),),
        routing_strategy="gap_fill",
        score=0.0,
        metrics=metrics,
        objectives=objectives,
    )
    assert cand.objectives is objectives
