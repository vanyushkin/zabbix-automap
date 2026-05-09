"""F-5 reproducer: AdaptiveLayoutAlgorithm.compute() must not mutate input tree."""

from __future__ import annotations

import copy

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm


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


def _two_city_tree() -> TopologyTree:
    cities = []
    for i in range(2):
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
                label=f"c{i}",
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


def test_compute_does_not_mutate_input_tree() -> None:
    """compute() must produce fresh nodes; input tree must remain untouched."""
    tree = _two_city_tree()
    snapshot = copy.deepcopy(tree)
    algo = AdaptiveLayoutAlgorithm(
        lane_strategy="reserved",
        canvas_strategy="fit_to_content",
    )
    algo.compute(tree, capabilities=_caps())

    def _walk(a: HierarchyNode, b: HierarchyNode) -> None:
        assert a.geometry == b.geometry, (
            f"node {a.id}: geometry mutated. before={b.geometry}, after={a.geometry}"
        )
        assert a.metadata.lane_grid == b.metadata.lane_grid, (
            f"node {a.id}: metadata.lane_grid mutated"
        )
        assert a.metadata.extra == b.metadata.extra, f"node {a.id}: metadata.extra mutated"
        assert len(a.children) == len(b.children)
        for ac, bc in zip(a.children, b.children, strict=True):
            _walk(ac, bc)

    _walk(tree.root, snapshot.root)
