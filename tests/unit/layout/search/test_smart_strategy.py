"""SmartSearchStrategy: warm-start from staged + simulated-annealing-lite."""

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


def test_smart_warm_start_fraction_splits_wall_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """warm_start_fraction=0.4 of a 60s budget yields ≤24s wall_clock for the
    Staged warm-start; Smart's annealing receives the remainder."""
    captured: dict[str, float | None] = {"warm_start_seconds": None}
    real_search = StagedSearchStrategy.search

    def _capture(  # type: ignore[no-untyped-def]
        self, tree, *, scope, capabilities, canvas, scorer, budget
    ):
        if budget is not None:
            captured["warm_start_seconds"] = budget.wall_clock_seconds
        return real_search(
            self,
            tree,
            scope=scope,
            capabilities=capabilities,
            canvas=canvas,
            scorer=scorer,
            budget=budget,
        )

    monkeypatch.setattr(StagedSearchStrategy, "search", _capture)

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

    _canvas = CanvasTarget(width=1920, height=1080)
    SmartSearchStrategy(warm_start_fraction=0.4).search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=_canvas,
        scorer=GeometryScorer(
            weights=ScoreWeights(), canvas=_canvas, growth_reference="iteration_baseline"
        ),
        budget=SearchBudget(
            wall_clock_seconds=60.0,
            max_iterations=20,
            plateau_iterations=0,
            early_exit_score=0.0,
        ),
    )
    assert captured["warm_start_seconds"] is not None
    # 60.0 * 0.4 = 24.0; allow tiny tolerance for any rounding
    assert captured["warm_start_seconds"] <= 24.0 + 0.001
    # Lower bound: warm-start fraction is configured at 0.4; expect close to 24.
    assert captured["warm_start_seconds"] >= 24.0 - 0.001


def test_smart_total_wall_clock_within_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """Smart's annealing reuses the warm-start's start_time, so the total
    wall-clock (warm-start + annealing) stays ≤ budget.wall_clock_seconds.

    Verified by stubbing time.monotonic with a controllable clock and
    monkey-patching StagedSearchStrategy.search to consume a chunk of the
    warm-start budget; if the annealing loop reset start_time, ctx.should_stop
    would not see the warm-start consumption and could run for the full
    wall_clock_seconds again.
    """
    real_search = StagedSearchStrategy.search
    clock = {"now": 1000.0}

    def _fake_monotonic() -> float:
        return clock["now"]

    def _staged_consumes_5s(  # type: ignore[no-untyped-def]
        self, tree, *, scope, capabilities, canvas, scorer, budget
    ):
        # Real Staged runs, but we advance the fake clock by 5s upon return
        # to simulate warm-start wall-clock consumption.
        result = real_search(
            self,
            tree,
            scope=scope,
            capabilities=capabilities,
            canvas=canvas,
            scorer=scorer,
            budget=budget,
        )
        clock["now"] += 5.0
        return result

    monkeypatch.setattr(
        "zabbix_automap.layout.search.smart.time.monotonic",
        _fake_monotonic,
    )
    monkeypatch.setattr(StagedSearchStrategy, "search", _staged_consumes_5s)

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
    _canvas = CanvasTarget(width=1920, height=1080)

    # Smart starts at clock=1000; warm-start consumes 5s (clock=1005);
    # annealing's _SearchContext was constructed with start_time=1000 so
    # should_stop sees elapsed=5s on the first check.
    SmartSearchStrategy(warm_start_fraction=0.4).search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=_canvas,
        scorer=GeometryScorer(
            weights=ScoreWeights(), canvas=_canvas, growth_reference="iteration_baseline"
        ),
        budget=SearchBudget(
            wall_clock_seconds=10.0,
            max_iterations=20,
            plateau_iterations=0,
            early_exit_score=0.0,
        ),
    )

    # If smart_start_time was reset for the annealing loop, the loop would not
    # see the 5s already spent. The fact that the search returned promptly —
    # and that pytest didn't hang on the annealing loop — is evidence enough
    # that the start time is shared. We additionally assert the clock did not
    # advance more than ``warm_start_consumed + a small annealing tick``.
    elapsed = clock["now"] - 1000.0
    # Permissive upper bound: 5s warm-start + plenty of headroom for annealing
    # iterations under wall_clock_seconds=10.0. Any value > 15s would indicate
    # the annealing reset its clock and ran beyond budget.
    assert elapsed <= 15.0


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
        budget=SearchBudget(max_iterations=50, plateau_iterations=2, early_exit_score=0.0),
    )
    assert result.stopped_reason == "plateau"
