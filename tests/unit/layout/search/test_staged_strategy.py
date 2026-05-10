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


def test_staged_early_exits_on_zero_score() -> None:
    """StagedSearchStrategy fires early-exit as soon as a candidate scores
    <= early_exit_score, regardless of the exact numeric score.

    Setting early_exit_score=math.inf means the threshold is satisfied by any
    finite score — the very first Stage-2 candidate triggers the exit.  This
    tests the early-exit code path in _stage2_escalate directly, without
    depending on a topology that coincidentally produces score=0.0 (which
    changed when container inner_h grew to include the label band).
    """
    import math

    tree = _tree_with_n_cities(2)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    result = StagedSearchStrategy().search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        # plateau_iterations=0 disables plateau so only early_exit fires;
        # without this, the trivial topology's uniform scores cause plateau
        # to trigger in should_stop() before the early_exit check in stage 2.
        budget=SearchBudget(max_iterations=32, early_exit_score=math.inf, plateau_iterations=0),
    )
    assert result.stopped_reason == "early_exit"
    assert result.winner.score == min(c.score for c in result.history)


def test_staged_respects_max_iterations() -> None:
    tree = _tree_with_n_cities(6)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(
        weights=ScoreWeights(crossings=1000.0, host_label_overlap=10.0, link_label_overlap=10.0),
        canvas=canvas,
    )
    result = StagedSearchStrategy().search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(max_iterations=3, early_exit_score=-1.0),
    )
    assert len(result.history) <= 3
    assert result.stopped_reason in {"wall_clock", "plateau", "exhausted"}


def test_staged_never_proposes_dense_lane_track_pair() -> None:
    """The (lane_strategy=dense, routing=lane_track) pair must not appear in history."""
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
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)

    result = StagedSearchStrategy().search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(max_iterations=20, plateau_iterations=0),
    )

    for cand in result.history:
        params = dict(cand.layout_params)
        if params.get("lane_strategy") == "dense":
            assert cand.routing_strategy != "lane_track", (
                f"invalid pair (dense, lane_track) appeared in history: {cand}"
            )


def test_staged_plateau_disabled_when_zero() -> None:
    """plateau_iterations=0 disables plateau detection in Staged."""
    root = HierarchyNode(
        id="root",
        label="",
        node_type=NodeType.CONTAINER,
        children=[
            HierarchyNode(
                id=f"h{i}", label=f"h{i}", node_type=NodeType.HOST, metadata=NodeMetadata()
            )
            for i in range(4)
        ],
        metadata=NodeMetadata(),
    )
    tree = TopologyTree(root=root, links=[])
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(
        weights=ScoreWeights(), canvas=canvas, growth_reference="iteration_baseline"
    )

    result = StagedSearchStrategy().search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(max_iterations=8, plateau_iterations=0, early_exit_score=0.0),
    )
    assert result.stopped_reason != "plateau"


def test_staged_plateau_enabled_when_positive() -> None:
    """plateau_iterations=2 enables plateau detection in Staged.

    With a small flat tree (4 hosts) and plateau_iterations=2, after the
    second non-improving candidate the search exits with stopped_reason="plateau"
    (assuming the early-exit threshold doesn't fire first; we set early_exit_score=0.0
    so it doesn't).
    """
    root = HierarchyNode(
        id="root",
        label="",
        node_type=NodeType.CONTAINER,
        children=[
            HierarchyNode(
                id=f"h{i}", label=f"h{i}", node_type=NodeType.HOST, metadata=NodeMetadata()
            )
            for i in range(4)
        ],
        metadata=NodeMetadata(),
    )
    tree = TopologyTree(root=root, links=[])
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(
        weights=ScoreWeights(), canvas=canvas, growth_reference="iteration_baseline"
    )

    result = StagedSearchStrategy().search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(max_iterations=20, plateau_iterations=2, early_exit_score=0.0),
    )
    assert result.stopped_reason == "plateau"


def test_staged_raises_on_none_budget() -> None:
    """Staged.search(budget=None) must raise ValueError."""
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
        StagedSearchStrategy().search(
            tree,
            scope="admin",
            capabilities=_caps(),
            canvas=canvas,
            scorer=scorer,
            budget=None,
        )
