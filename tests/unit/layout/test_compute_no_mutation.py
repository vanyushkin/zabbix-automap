"""compute() purity contract: AdaptiveLayoutAlgorithm.compute() must not mutate input tree."""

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


def test_compute_does_not_mutate_input_tree() -> None:
    """compute() must be pure with respect to its input tree.

    Reserved-lane path is the most mutation-prone (populate_lane_grids
    writes to node.metadata.lane_grid). If the test fails, the
    defensive deepcopy at the top of compute() has been removed without
    converting all internal mutations to functional updates.
    """
    tree = TopologyTree(
        root=HierarchyNode(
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
        ),
        links=[],
    )
    snapshot = copy.deepcopy(tree)
    capabilities = RendererCapabilities(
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

    algo = AdaptiveLayoutAlgorithm(lane_strategy="reserved")
    _ = algo.compute(tree, capabilities=capabilities)

    def _node_eq(a: HierarchyNode, b: HierarchyNode) -> bool:
        if a.id != b.id or a.label != b.label or a.node_type != b.node_type:
            return False
        if a.geometry != b.geometry:
            return False
        if a.metadata != b.metadata:
            return False
        if len(a.children) != len(b.children):
            return False
        return all(_node_eq(ca, cb) for ca, cb in zip(a.children, b.children, strict=False))

    assert _node_eq(tree.root, snapshot.root), (
        "compute() must not mutate input tree; observed differences"
    )
