"""NoSearchStrategy: matches historical Pipeline behaviour."""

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
from zabbix_automap.layout.search.no_search import NoSearchStrategy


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


def _minimal_tree() -> TopologyTree:
    host = HierarchyNode(
        id="h1",
        label="h1",
        node_type=NodeType.HOST,
        children=[],
        metadata=NodeMetadata(),
    )
    container = HierarchyNode(
        id="c1",
        label="c1",
        node_type=NodeType.CONTAINER,
        children=[host],
        metadata=NodeMetadata(),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[container],
        metadata=NodeMetadata(),
    )
    return TopologyTree(root=root, links=[])


def test_no_search_returns_single_candidate() -> None:
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    result = NoSearchStrategy().search(
        _minimal_tree(),
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(),
    )
    assert len(result.history) == 1
    assert result.winner.routing_strategy in {"lane_track", "gap_fill", "astar"}
    assert result.stopped_reason == "exhausted"


def test_no_search_picks_gap_fill_for_client_scope() -> None:
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    result = NoSearchStrategy().search(
        _minimal_tree(),
        scope="client",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(),
    )
    assert result.winner.routing_strategy == "gap_fill"


def test_no_search_accepts_none_budget() -> None:
    """NoSearchStrategy.search must accept budget=None and not raise."""
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    result = NoSearchStrategy().search(
        _minimal_tree(),
        scope="client",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=None,
    )
    # NoSearch must produce a SearchResult; stopped_reason still "exhausted"
    # (will be renamed to "no_search" in T16). Don't be picky about value.
    assert result is not None
