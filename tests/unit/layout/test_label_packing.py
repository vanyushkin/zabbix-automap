"""F-12 reproducer: adjacent labels in same row must not overlap horizontally."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm
from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder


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


def test_adjacent_host_labels_do_not_overlap_horizontally() -> None:
    """Two hosts with similar-length labels in the same row must have
    non-overlapping host_label rects. The gap between adjacent labels
    must be >= 0 (preferably >= some minimum margin)."""
    long_label_a = "vm-mos-00-00"  # 12 chars
    long_label_b = "router-mos-00"  # 13 chars
    host_a = HierarchyNode(
        id="ha",
        label=long_label_a,
        node_type=NodeType.HOST,
        children=[],
        metadata=NodeMetadata(),
    )
    host_b = HierarchyNode(
        id="hb",
        label=long_label_b,
        node_type=NodeType.HOST,
        children=[],
        metadata=NodeMetadata(),
    )
    container = HierarchyNode(
        id="c",
        label="container",
        node_type=NodeType.CONTAINER,
        children=[host_a, host_b],
        metadata=NodeMetadata(),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[container],
        metadata=NodeMetadata(),
    )
    tree = TopologyTree(root=root, links=[])

    algo = AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content")
    layout = algo.compute(tree, capabilities=_caps())

    sg = ScoringGeometryBuilder(_caps()).build(layout)
    host_labels = [lb for lb in sg.label_rects if lb.kind == "host_label"]
    assert len(host_labels) == 2
    a = next(lb for lb in host_labels if lb.owner_id == "ha")
    b = next(lb for lb in host_labels if lb.owner_id == "hb")

    # If they're in the same row (same y), assert horizontal gap is large
    # enough to absorb a few pixels of font-rendering slack. Zabbix's actual
    # rendered glyph widths can exceed our `len * font_char_px` prediction by
    # a few pixels (proportional fonts), so a 0-px theoretical gap can become
    # a real visual overlap. F-12 introduces a `label_horizontal_margin_px`
    # capability that adds breathing room around every label.
    if abs(a.rect.y - b.rect.y) < a.rect.height:
        a_right = a.rect.x + a.rect.width
        b_right = b.rect.x + b.rect.width
        if a.rect.x < b.rect.x:
            gap = b.rect.x - a_right
        else:
            gap = a.rect.x - b_right
        # Require at least 2 * label_horizontal_margin_px between adjacent
        # labels (margin on each side compounds to a full inter-label gap).
        min_gap = 2 * _caps().label_horizontal_margin_px
        assert gap >= min_gap, (
            f"Labels too close horizontally (gap={gap} < {min_gap}): "
            f"a={a.rect}, b={b.rect}"
        )
