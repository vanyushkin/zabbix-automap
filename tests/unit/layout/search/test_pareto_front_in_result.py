"""SearchResult.pareto_front is populated by every strategy."""

from __future__ import annotations

import random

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


def test_no_search_populates_pareto_front_with_single_candidate() -> None:
    tree = _tree(3)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    result = NoSearchStrategy().search(
        tree, scope="client", capabilities=_caps(), canvas=canvas, scorer=scorer, budget=None
    )
    assert len(result.pareto_front) == 1
    assert result.pareto_front[0] is result.winner


def test_staged_populates_pareto_front_non_empty() -> None:
    tree = _tree(4)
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
    assert len(result.pareto_front) >= 1


def test_smart_populates_pareto_front_non_empty() -> None:
    tree = _tree(4)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    result = SmartSearchStrategy(rng=random.Random(42)).search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(max_iterations=12),
    )
    assert len(result.pareto_front) >= 1
