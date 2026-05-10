"""Phase G1: container_label rect models only the title band, not full container.

The title-band-only rect aligns the container_label_overlap metric with
what Zabbix actually renders: a fixed header band at the top of the
container rectangle, NOT the full container body.

Using the full container height would make container_label_overlap
dominate score at 88-89% of total because every segment routed through
the container body (e.g. inter-city links) would count as overlapping
the container's title, even though the title occupies only the top ~24 px.
"""

from __future__ import annotations

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LayoutResult,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder

_CONTAINER_LABEL_PX = 30  # non-default to make the assertion unambiguous


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=True,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=True,
        supports_explicit_layout=True,
        container_label_px=_CONTAINER_LABEL_PX,
    )


def _layout_with_container(container_w: int = 100, container_h: int = 200) -> LayoutResult:
    """Minimal LayoutResult: root → one non-root container."""
    container = HierarchyNode(
        id="c1",
        label="Test City",
        node_type=NodeType.CONTAINER,
        children=[],
        metadata=NodeMetadata(),
        geometry=Geometry(x=50, y=80, width=container_w, height=container_h),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[container],
        metadata=NodeMetadata(),
        geometry=Geometry(x=0, y=0, width=container_w + 100, height=container_h + 100),
    )
    tree = TopologyTree(root=root, links=[])
    return LayoutResult(
        tree=tree,
        canvas=Geometry(0, 0, container_w + 100, container_h + 100),
        icon_size=24,
        scale=1.0,
    )


def test_container_label_rect_height_equals_band_only() -> None:
    """container_label rect height == caps.container_label_px (title band only).

    Prior to G1, the wrong height would cause the scorer to treat every
    segment traversing a container's body as crossing the label band,
    inflating container_label_overlap to 88-89% of total score.
    """
    caps = _caps()
    layout = _layout_with_container(container_w=100, container_h=200)
    sg = ScoringGeometryBuilder(caps).build(layout)

    container_labels = [lb for lb in sg.label_rects if lb.kind == "container_label"]
    assert len(container_labels) == 1, "expected exactly one container_label box"

    lbl = container_labels[0]
    assert lbl.rect.height == _CONTAINER_LABEL_PX, (
        f"container_label height must equal caps.container_label_px={_CONTAINER_LABEL_PX}, "
        f"got {lbl.rect.height}. Full-height rect would be 200."
    )
    assert lbl.rect.height < 200, (
        "container_label rect must be shorter than the full container height (200 px)"
    )


def test_container_label_rect_at_top_of_container() -> None:
    """container_label rect.y == container.y — band is pinned to the top edge."""
    caps = _caps()
    layout = _layout_with_container(container_w=100, container_h=200)
    sg = ScoringGeometryBuilder(caps).build(layout)

    container_labels = [lb for lb in sg.label_rects if lb.kind == "container_label"]
    assert len(container_labels) == 1

    lbl = container_labels[0]
    # The container's top-left y is 80 (see _layout_with_container).
    assert lbl.rect.y == 80, (
        f"container_label rect.y should match container.y=80, got {lbl.rect.y}. "
        "The title band must be at the top of the container, not centred or at the bottom."
    )


def test_container_label_rect_width_equals_full_container_width() -> None:
    """container_label rect width == container width (title spans edge-to-edge).

    Zabbix renders the title band across the full container width, not just
    the text width. This test locks in commit 69fc3eb's correct width fix.
    """
    caps = _caps()
    layout = _layout_with_container(container_w=400, container_h=200)
    sg = ScoringGeometryBuilder(caps).build(layout)

    container_labels = [lb for lb in sg.label_rects if lb.kind == "container_label"]
    assert len(container_labels) == 1

    lbl = container_labels[0]
    assert lbl.rect.width == 400, (
        f"container_label width must equal container width=400, got {lbl.rect.width}."
    )
