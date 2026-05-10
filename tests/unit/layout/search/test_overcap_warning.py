"""When every candidate is over canvas_hard_cap, _build_result emits a warning."""

from __future__ import annotations

from zabbix_automap.contracts import IterationCandidate, LayoutResult
from zabbix_automap.contracts.layout import Geometry
from zabbix_automap.contracts.pareto import ObjectiveVector
from zabbix_automap.contracts.scoring import Metrics
from zabbix_automap.contracts.topology import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    TopologyTree,
)
from zabbix_automap.layout.search.staged import _build_result


def _make_candidate(
    *,
    over_hard_cap: bool = True,
    score: float = 1000.0,
) -> IterationCandidate:
    root = HierarchyNode(
        id="r",
        label="",
        node_type=NodeType.CONTAINER,
        children=[],
        metadata=NodeMetadata(),
    )
    layout = LayoutResult(
        tree=TopologyTree(root=root, links=[]),
        canvas=Geometry(x=0, y=0, width=1920, height=1080),
        icon_size=64,
        scale=1.0,
    )
    metrics = Metrics(
        crossings=0,
        host_label_overlap_px=0,
        link_label_overlap_px=0,
        canvas_aspect=1.78,
        aspect_deviation=0.0,
        canvas_growth_ratio=2.0,
        over_hard_cap=over_hard_cap,
    )
    return IterationCandidate(
        layout=layout,
        layout_params=(("lane_strategy", "dense"),),
        routing_strategy="gap_fill",
        score=score,
        metrics=metrics,
        objectives=ObjectiveVector(0.0, 0.0, 0.0, 0.0),
    )


def test_build_result_emits_warning_when_all_candidates_over_cap() -> None:
    history = [_make_candidate(over_hard_cap=True, score=s) for s in [1000.0, 1100.0, 1200.0]]
    result = _build_result(history, stopped="exhausted")

    assert any("canvas hard cap" in w.lower() for w in result.warnings), (
        f"expected over-cap warning, got: {result.warnings}"
    )


def test_build_result_no_warning_when_some_candidate_in_budget() -> None:
    overcap = _make_candidate(over_hard_cap=True, score=1000.0)
    in_budget = _make_candidate(over_hard_cap=False, score=42.0)
    history = [overcap, in_budget]
    result = _build_result(history, stopped="exhausted")

    assert result.warnings == ()


def test_build_result_no_warning_when_none_over_cap() -> None:
    history = [_make_candidate(over_hard_cap=False, score=float(i)) for i in range(3)]
    result = _build_result(history, stopped="exhausted")

    assert result.warnings == ()
