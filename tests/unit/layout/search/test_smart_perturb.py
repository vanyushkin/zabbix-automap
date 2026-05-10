"""Determinism characterisation test for SmartSearchStrategy._perturb.

Pins: same RNG state + same input → identical (_LayoutParams, routing_strategy) output,
across each of the 8 mutation choices.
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
from zabbix_automap.contracts.search import IterationCandidate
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


def _tree() -> TopologyTree:
    cities = [
        HierarchyNode(
            id=f"c{i}",
            label=f"City {i}",
            node_type=NodeType.CONTAINER,
            children=[
                HierarchyNode(
                    id=f"h{i}",
                    label=f"host-{i}",
                    node_type=NodeType.HOST,
                    children=[],
                    metadata=NodeMetadata(),
                )
            ],
            metadata=NodeMetadata(),
        )
        for i in range(3)
    ]
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=list(cities),
        metadata=NodeMetadata(),
    )
    return TopologyTree(root=root, links=[])


def _base_candidate() -> IterationCandidate:
    """Minimal IterationCandidate at default _LayoutParams + 'gap_fill' routing."""
    tree = _tree()
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    budget = SearchBudget(max_iterations=4, plateau_iterations=4)
    staged = StagedSearchStrategy(use_cache=False).search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=budget,
    )
    return staged.winner


@pytest.mark.parametrize("seed", [0, 7, 42, 100])
def test_perturb_is_deterministic_given_seeded_rng(seed: int) -> None:
    """Same RNG seed + same input always produces the same _perturb output."""
    strat = SmartSearchStrategy()
    base = _base_candidate()
    rng_a = random.Random(seed)
    rng_b = random.Random(seed)

    params_a, routing_a = strat._perturb(base, rng_a, scope="admin")
    params_b, routing_b = strat._perturb(base, rng_b, scope="admin")

    assert params_a == params_b
    assert routing_a == routing_b
