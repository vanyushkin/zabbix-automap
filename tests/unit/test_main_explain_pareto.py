"""CLI _print_explain emits a Pareto-front summary block."""

from __future__ import annotations

import io
import math
from contextlib import redirect_stdout

from zabbix_automap.contracts import (
    IterationCandidate,
    LayoutResult,
    SearchResult,
)
from zabbix_automap.contracts.layout import Geometry
from zabbix_automap.contracts.pareto import ObjectiveVector
from zabbix_automap.contracts.scoring import Metrics
from zabbix_automap.contracts.topology import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    TopologyTree,
)
from zabbix_automap.main import _print_explain


def _layout() -> LayoutResult:
    root = HierarchyNode(
        id="r",
        label="",
        node_type=NodeType.CONTAINER,
        children=[],
        metadata=NodeMetadata(),
    )
    return LayoutResult(
        tree=TopologyTree(root=root, links=[]),
        canvas=Geometry(x=0, y=0, width=1920, height=1080),
        icon_size=64,
        scale=1.0,
    )


def _cand(score: float, obj: ObjectiveVector, *, over_cap: bool = False) -> IterationCandidate:
    return IterationCandidate(
        layout=_layout(),
        layout_params=(("k", "v"),),
        routing_strategy="gap_fill",
        score=score,
        metrics=Metrics(
            crossings=0,
            label_overlap_px=0,
            canvas_aspect=1.78,
            aspect_deviation=0.0,
            canvas_growth_ratio=1.0,
            over_hard_cap=over_cap,
        ),
        objectives=obj,
    )


def test_print_explain_includes_pareto_block_with_multiple_front_members() -> None:
    a = _cand(10.0, ObjectiveVector(0, 5, 5, 0))  # min link, max label
    b = _cand(10.0, ObjectiveVector(5, 0, 5, 0))  # max link, min label
    c = _cand(20.0, ObjectiveVector(5, 5, 5, 5))  # dominated
    result = SearchResult(
        winner=a,
        history=(a, b, c),
        stopped_reason="exhausted",
        pareto_front=(a, b),
    )
    buf = io.StringIO()
    with redirect_stdout(buf):
        _print_explain([("test_map", result)])
    out = buf.getvalue()
    assert "Pareto front: 2/3" in out
    assert "link_clarity" in out
    assert "label_clarity" in out
    assert "container_respect" in out
    assert "canvas_fit" in out


def test_print_explain_single_front_candidate_shows_none() -> None:
    a = _cand(10.0, ObjectiveVector(1, 2, 3, 4))
    result = SearchResult(
        winner=a, history=(a,), stopped_reason="no_search", pareto_front=(a,)
    )
    buf = io.StringIO()
    with redirect_stdout(buf):
        _print_explain([("test_map", result)])
    out = buf.getvalue()
    # When only one eligible candidate, the multi-line block is suppressed.
    assert "Pareto front: <none>" in out or "Pareto front: 1/1" in out


def test_print_explain_all_capped_shows_none() -> None:
    a = _cand(math.inf, ObjectiveVector(0, 0, 0, math.inf), over_cap=True)
    result = SearchResult(
        winner=a, history=(a,), stopped_reason="exhausted", pareto_front=()
    )
    buf = io.StringIO()
    with redirect_stdout(buf):
        _print_explain([("test_map", result)])
    out = buf.getvalue()
    assert "Pareto front: <none>" in out
