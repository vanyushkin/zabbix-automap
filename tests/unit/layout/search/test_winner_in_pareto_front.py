"""Invariant: search winner is always a member of the Pareto front.

This holds mathematically because score == sum of objectives, and the
sum is monotone in each axis: a candidate with the minimum scalar score
cannot be Pareto-dominated by any other candidate (any other candidate
better on all axes would have a smaller sum).
"""

from __future__ import annotations

import random

import pytest

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    SearchBudget,
    TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget, ScoreWeights
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.search.no_search import NoSearchStrategy
from zabbix_automap.layout.search.smart import SmartSearchStrategy
from zabbix_automap.layout.search.staged import StagedSearchStrategy


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=False,
        supports_explicit_layout=True,
        font_char_px=8,
        label_below_icon_px=40,
        container_label_px=24,
    )


def _tree(n: int) -> TopologyTree:
    cities = [
        HierarchyNode(
            id=f"c{i}",
            label=f"c{i}",
            node_type=NodeType.CONTAINER,
            children=[
                HierarchyNode(
                    id=f"h{i}",
                    label=f"h{i}",
                    node_type=NodeType.HOST,
                    children=[],
                    metadata=NodeMetadata(),
                ),
            ],
            metadata=NodeMetadata(),
        )
        for i in range(n)
    ]
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=list(cities),
        metadata=NodeMetadata(),
    )
    return TopologyTree(root=root, links=[])


@pytest.mark.parametrize("n_hosts", [2, 4, 6, 8])
def test_staged_winner_in_front(n_hosts: int) -> None:
    tree = _tree(n_hosts)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    result = StagedSearchStrategy().search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(max_iterations=12),
    )
    if all(c.metrics.over_hard_cap for c in result.history):
        pytest.skip("All candidates over hard cap; front empty by design")
    assert any(c is result.winner for c in result.pareto_front)


@pytest.mark.parametrize("seed", [0, 1, 7, 42, 100])
def test_smart_winner_in_front(seed: int) -> None:
    tree = _tree(4)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    result = SmartSearchStrategy(rng=random.Random(seed)).search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(max_iterations=12),
    )
    if all(c.metrics.over_hard_cap for c in result.history):
        pytest.skip("All candidates over hard cap; front empty by design")
    assert any(c is result.winner for c in result.pareto_front)


def test_no_search_winner_in_front() -> None:
    tree = _tree(3)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    result = NoSearchStrategy().search(
        tree, scope="client", capabilities=_caps(), canvas=canvas, scorer=scorer, budget=None
    )
    if all(c.metrics.over_hard_cap for c in result.history):
        pytest.skip("All candidates over hard cap; front empty by design")
    assert any(c is result.winner for c in result.pareto_front)
