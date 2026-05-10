"""Tests for _aggregate_search_results winner_aspect_deviation wiring."""

from __future__ import annotations

import pytest

from zabbix_automap.calibration.cli_glue import _aggregate_search_results
from zabbix_automap.contracts.layout import Geometry, LayoutResult
from zabbix_automap.contracts.pareto import ObjectiveVector
from zabbix_automap.contracts.scoring import Metrics
from zabbix_automap.contracts.search import IterationCandidate, SearchResult
from zabbix_automap.contracts.topology import HierarchyNode, NodeType, TopologyTree


def _make_layout_result() -> LayoutResult:
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER)
    tree = TopologyTree(root=root, links=[])
    return LayoutResult(
        tree=tree,
        canvas=Geometry(x=0, y=0, width=1920, height=1080),
        icon_size=64,
        scale=1.0,
    )


def _make_candidate(aspect_deviation: float = 0.0) -> IterationCandidate:
    metrics = Metrics(
        crossings=0,
        host_label_overlap_px=0,
        link_label_overlap_px=0,
        canvas_aspect=1.78,
        aspect_deviation=aspect_deviation,
        canvas_growth_ratio=1.0,
    )
    return IterationCandidate(
        layout=_make_layout_result(),
        layout_params=(("cell_size_ratio", 8),),
        routing_strategy="lane_track",
        score=0.0,
        metrics=metrics,
        objectives=ObjectiveVector(0.0, 0.0, 0.0, 0.0),
    )


def _make_search_result(aspect_deviation: float = 0.0) -> SearchResult:
    cand = _make_candidate(aspect_deviation=aspect_deviation)
    return SearchResult(
        winner=cand,
        history=(cand,),
        stopped_reason="no_search",
        pareto_front=(cand,),
    )


def test_aggregate_search_results_empty_history_returns_zero_aspect_deviation() -> None:
    """Empty search history yields winner_aspect_deviation=0.0."""
    summary = _aggregate_search_results("fixture_a", [])
    assert summary.winner_aspect_deviation == pytest.approx(0.0)


def test_aggregate_search_results_wires_winner_aspect_deviation() -> None:
    """winner_aspect_deviation is the mean aspect_deviation across winners."""
    history = [
        ("map_a", _make_search_result(aspect_deviation=0.6)),
        ("map_b", _make_search_result(aspect_deviation=0.4)),
    ]
    summary = _aggregate_search_results("fixture_x", history)
    # Mean of 0.6 and 0.4 = 0.5
    assert summary.winner_aspect_deviation == pytest.approx(0.5)


def test_aggregate_search_results_single_map_aspect_deviation() -> None:
    """Single-map fixture: winner_aspect_deviation equals that map's aspect_deviation."""
    history = [("map_a", _make_search_result(aspect_deviation=0.75))]
    summary = _aggregate_search_results("fixture_y", history)
    assert summary.winner_aspect_deviation == pytest.approx(0.75)


def test_aggregate_search_results_zero_aspect_deviation_perfect_fit() -> None:
    """When aspect_deviation is 0 for all maps, field is 0."""
    history = [
        ("map_a", _make_search_result(aspect_deviation=0.0)),
        ("map_b", _make_search_result(aspect_deviation=0.0)),
    ]
    summary = _aggregate_search_results("fixture_z", history)
    assert summary.winner_aspect_deviation == pytest.approx(0.0)
