"""Tests for pareto_front() — non-dominated subset extraction."""

from __future__ import annotations

import math

from zabbix_automap.contracts import IterationCandidate, LayoutResult
from zabbix_automap.contracts.layout import Geometry
from zabbix_automap.contracts.pareto import ObjectiveVector, pareto_front
from zabbix_automap.contracts.scoring import Metrics
from zabbix_automap.contracts.topology import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    TopologyTree,
)


def _layout() -> LayoutResult:
    root = HierarchyNode(
        id="root",
        label="",
        node_type=NodeType.CONTAINER,
        children=[],
        metadata=NodeMetadata(),
    )
    tree = TopologyTree(root=root, links=[])
    canvas = Geometry(x=0, y=0, width=1920, height=1080)
    return LayoutResult(tree=tree, canvas=canvas, icon_size=64, scale=1.0)


def _cand(
    *,
    objectives: ObjectiveVector,
    score: float | None = None,
    over_cap: bool = False,
    label: str = "",
) -> IterationCandidate:
    metrics = Metrics(
        crossings=0,
        host_label_overlap_px=0,
        link_label_overlap_px=0,
        canvas_aspect=1.78,
        aspect_deviation=0.0,
        canvas_growth_ratio=1.0,
        over_hard_cap=over_cap,
    )
    return IterationCandidate(
        layout=_layout(),
        layout_params=(("label", label),),
        routing_strategy="gap_fill",
        score=score if score is not None else objectives.total(),
        metrics=metrics,
        objectives=objectives,
    )


def test_pareto_front_empty_input() -> None:
    assert pareto_front([]) == ()


def test_pareto_front_single_candidate_returns_self() -> None:
    cand = _cand(objectives=ObjectiveVector(1, 2, 3, 4))
    assert pareto_front([cand]) == (cand,)


def test_pareto_front_all_equal_keeps_all() -> None:
    a = _cand(objectives=ObjectiveVector(1, 1, 1, 1), label="a")
    b = _cand(objectives=ObjectiveVector(1, 1, 1, 1), label="b")
    front = pareto_front([a, b])
    assert front == (a, b)


def test_pareto_front_strict_dominance_drops_dominated() -> None:
    better = _cand(objectives=ObjectiveVector(1, 1, 1, 1), label="better")
    worse = _cand(objectives=ObjectiveVector(2, 2, 2, 2), label="worse")
    assert pareto_front([better, worse]) == (better,)
    assert pareto_front([worse, better]) == (better,)


def test_pareto_front_three_way_partial_orders() -> None:
    a = _cand(objectives=ObjectiveVector(1, 5, 5, 5), label="a")  # best on link
    b = _cand(objectives=ObjectiveVector(5, 1, 5, 5), label="b")  # best on label
    c = _cand(objectives=ObjectiveVector(5, 5, 5, 5), label="c")  # dominated by a and b
    front = pareto_front([a, b, c])
    # IterationCandidate contains LayoutResult (non-frozen), so it's unhashable;
    # use identity-based membership check instead of set comparison.
    assert len(front) == 2
    assert any(f is a for f in front)
    assert any(f is b for f in front)
    assert not any(f is c for f in front)


def test_pareto_front_excludes_over_hard_cap_candidates() -> None:
    good = _cand(objectives=ObjectiveVector(5, 5, 5, 5), label="good")
    capped = _cand(
        objectives=ObjectiveVector(0, 0, 0, math.inf),
        score=math.inf,
        over_cap=True,
        label="capped",
    )
    front = pareto_front([good, capped])
    assert front == (good,)


def test_pareto_front_preserves_insertion_order() -> None:
    a = _cand(objectives=ObjectiveVector(1, 5, 5, 5), label="a")
    b = _cand(objectives=ObjectiveVector(5, 1, 5, 5), label="b")
    c = _cand(objectives=ObjectiveVector(5, 5, 1, 5), label="c")
    front = pareto_front([c, a, b])
    assert front == (c, a, b)  # all three non-dominated; original order preserved


def test_pareto_front_all_capped_returns_empty() -> None:
    a = _cand(objectives=ObjectiveVector(0, 0, 0, math.inf), score=math.inf, over_cap=True)
    b = _cand(objectives=ObjectiveVector(0, 0, 0, math.inf), score=math.inf, over_cap=True)
    assert pareto_front([a, b]) == ()
