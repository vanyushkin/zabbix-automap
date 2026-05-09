"""Hypothesis property tests for layout-search strategies."""

from __future__ import annotations

import random

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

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


@st.composite
def _topology_strategy(draw: st.DrawFn) -> TopologyTree:
    n = draw(st.integers(min_value=2, max_value=8))
    cities = []
    for i in range(n):
        n_hosts = draw(st.integers(min_value=1, max_value=3))
        hosts = [
            HierarchyNode(
                id=f"h{i}_{j}",
                label=f"h{i}_{j}",
                node_type=NodeType.HOST,
                children=[],
                metadata=NodeMetadata(),
            )
            for j in range(n_hosts)
        ]
        cities.append(
            HierarchyNode(
                id=f"c{i}",
                label=f"c{i}",
                node_type=NodeType.CONTAINER,
                children=list(hosts),
                metadata=NodeMetadata(),
            )
        )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=list(cities),
        metadata=NodeMetadata(),
    )
    return TopologyTree(root=root, links=[])


@settings(
    deadline=None,
    max_examples=10,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(tree=_topology_strategy())
def test_smart_never_worse_than_staged(tree: TopologyTree) -> None:
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    budget = SearchBudget(max_iterations=20)
    staged = StagedSearchStrategy().search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=budget,
    )
    smart = SmartSearchStrategy(rng=random.Random(0)).search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=budget,
    )
    assert smart.winner.score <= staged.winner.score


@settings(
    deadline=None,
    max_examples=10,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(tree=_topology_strategy())
def test_staged_deterministic(tree: TopologyTree) -> None:
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    budget = SearchBudget(max_iterations=20)
    a = StagedSearchStrategy().search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=budget,
    )
    b = StagedSearchStrategy().search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=budget,
    )
    assert a.winner.score == b.winner.score
    assert a.winner.layout_params == b.winner.layout_params
