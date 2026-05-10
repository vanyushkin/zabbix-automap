"""Smart's perturbation menu can produce routing_strategy='hybrid'."""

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
        children=cities,
        metadata=NodeMetadata(),
    )
    return TopologyTree(root=root, links=[])


def test_smart_can_propose_hybrid_routing() -> None:
    tree = _tree(4)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    # plateau_iterations=0 disables the "no improvement" early-exit so
    # all 40 iterations actually run. With a flat 4-host/no-link tree the
    # routing strategy can't change the score (there's nothing to route),
    # so any plateau threshold > 0 trips long before the perturbation
    # menu can cycle into ``hybrid``.
    result = SmartSearchStrategy(rng=random.Random(0)).search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(max_iterations=40, plateau_iterations=0),
    )
    routings = {c.routing_strategy for c in result.history}
    # With 40 iterations and seeded rng, hybrid should appear at least once
    assert "hybrid" in routings, f"got routings={routings}"
