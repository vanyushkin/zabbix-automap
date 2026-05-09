"""StagedSearchStrategy: enumeration + escalation."""

from __future__ import annotations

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


def _tree_with_n_cities(n: int) -> TopologyTree:
    cities = []
    for i in range(n):
        host = HierarchyNode(
            id=f"h{i}",
            label=f"h{i}",
            node_type=NodeType.HOST,
            children=[],
            metadata=NodeMetadata(),
        )
        cities.append(
            HierarchyNode(
                id=f"c{i}",
                label=f"city{i}",
                node_type=NodeType.CONTAINER,
                children=[host],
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


def test_staged_enumerates_multiple_layout_candidates() -> None:
    """Stage 1 should produce N>1 candidates with distinct layout_params."""
    tree = _tree_with_n_cities(6)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    result = StagedSearchStrategy().search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(max_iterations=32),
    )
    distinct_params = {c.layout_params for c in result.history}
    assert len(distinct_params) >= 4, (
        f"Stage 1 should enumerate >=4 layout configs; got {len(distinct_params)}"
    )


def test_staged_winner_has_lowest_score_in_history() -> None:
    tree = _tree_with_n_cities(4)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    result = StagedSearchStrategy().search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(),
    )
    assert result.winner.score == min(c.score for c in result.history)
