"""SmartSearchStrategy: warm-start from staged + simulated-annealing-lite."""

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
                )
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


def test_smart_never_worse_than_staged() -> None:
    tree = _tree(6)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    budget = SearchBudget(max_iterations=24)

    staged = StagedSearchStrategy().search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=budget,
    )
    smart = SmartSearchStrategy(rng=random.Random(42)).search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=budget,
    )
    assert smart.winner.score <= staged.winner.score


def test_smart_history_includes_staged_warmstart() -> None:
    tree = _tree(4)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    smart = SmartSearchStrategy(rng=random.Random(42)).search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(max_iterations=20),
    )
    assert len(smart.history) >= 1


def test_smart_never_proposes_dense_lane_track_pair() -> None:
    """The (lane_strategy=dense, routing=lane_track) pair must not appear in history."""
    tree = _tree(4)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)

    result = SmartSearchStrategy(rng=random.Random(42)).search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(max_iterations=40, plateau_iterations=0),
    )

    for cand in result.history:
        params = dict(cand.layout_params)
        if params.get("lane_strategy") == "dense":
            assert cand.routing_strategy != "lane_track", (
                f"invalid pair (dense, lane_track) appeared in history: {cand}"
            )


def test_smart_raises_on_none_budget() -> None:
    """SmartSearchStrategy.search(budget=None) must raise ValueError."""
    import pytest

    root = HierarchyNode(
        id="root",
        label="",
        node_type=NodeType.CONTAINER,
        children=[],
        metadata=NodeMetadata(),
    )
    tree = TopologyTree(root=root, links=[])
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(
        weights=ScoreWeights(), canvas=canvas, growth_reference="iteration_baseline"
    )
    with pytest.raises(ValueError, match="budget is required"):
        SmartSearchStrategy(rng=random.Random(42)).search(
            tree,
            scope="admin",
            capabilities=_caps(),
            canvas=canvas,
            scorer=scorer,
            budget=None,
        )


def test_smart_respects_budget_plateau_iterations() -> None:
    """Setting plateau_iterations=2 must make Smart exit on plateau detection.

    A 4-host tree gives the annealing loop few options to improve on the
    warm-start winner, so plateau triggers quickly with a low threshold.
    early_exit_score=0.0 prevents the staged warm-start from short-circuiting
    via early_exit (all scores are positive, so early_exit never fires).
    """
    root = HierarchyNode(
        id="root",
        label="",
        node_type=NodeType.CONTAINER,
        children=[
            HierarchyNode(
                id=f"h{i}",
                label=f"h{i}",
                node_type=NodeType.HOST,
                metadata=NodeMetadata(),
            )
            for i in range(4)
        ],
        metadata=NodeMetadata(),
    )
    tree = TopologyTree(root=root, links=[])
    canvas = CanvasTarget(width=1920, height=1080)
    scorer = GeometryScorer(
        weights=ScoreWeights(), canvas=canvas, growth_reference="iteration_baseline"
    )

    result = SmartSearchStrategy().search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(
            max_iterations=50, plateau_iterations=2, early_exit_score=0.0
        ),
    )
    assert result.stopped_reason == "plateau"
