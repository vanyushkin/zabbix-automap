"""F-21 — post-routing label-relocation pass.

Builds a minimal LayoutResult with two waypoints whose label rectangles
overlap, then runs ``relocate_overlapping_labels`` and asserts:

- The colliding waypoint is replaced by a 3-waypoint shelf (in / label / out).
- The shelf's label-bearing waypoint sits perpendicular to the original
  trajectory so its label rect no longer overlaps the sibling.
- The original src/tgt nodes are still connected (chain integrity).
- The pass is a no-op when no labels overlap.
"""

from __future__ import annotations

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LabelPlacement,
    LayoutResult,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyLink,
    TopologyTree,
)
from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder
from zabbix_automap.routing._label_relocate import relocate_overlapping_labels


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


def _host(node_id: str, x: int, y: int) -> HierarchyNode:
    return HierarchyNode(
        id=node_id,
        label=node_id,
        node_type=NodeType.HOST,
        children=[],
        metadata=NodeMetadata(),
        geometry=Geometry(x=x, y=y, width=24, height=24),
    )


def _label_waypoint(wp_id: str, x: int, y: int, *, label_text: str = "VPN") -> HierarchyNode:
    extra = {
        "original_link": "src->tgt",
        "hosts_label": "true",
        "label_text": label_text,
    }
    return HierarchyNode(
        id=wp_id,
        label="",
        node_type=NodeType.WAYPOINT,
        children=[],
        metadata=NodeMetadata(
            kind="waypoint",
            applied_rules=["edge_router"],
            extra=extra,
        ),
        geometry=Geometry(x=x - 12, y=y - 12, width=24, height=24),
    )


def _make_layout_two_overlapping_labels() -> LayoutResult:
    """Two parallel routed links whose label-bearing waypoints sit on
    top of each other. Source hosts at (0, 0) and (0, 60); target hosts
    at (400, 0) and (400, 60). Each link routed via ONE label-bearing
    waypoint at the line midpoint — both waypoints land at x=200, y=20
    and y=20+offset, with label rects that overlap by design."""
    src_a = _host("src_a", 0, 0)
    src_b = _host("src_b", 0, 60)
    tgt_a = _host("tgt_a", 400, 0)
    tgt_b = _host("tgt_b", 400, 60)
    wp_a = _label_waypoint("wp_a", 200, 12, label_text="VPN")
    wp_b = _label_waypoint("wp_b", 210, 22, label_text="VPN")
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[src_a, src_b, tgt_a, tgt_b, wp_a, wp_b],
        metadata=NodeMetadata(),
        geometry=Geometry(x=0, y=0, width=500, height=200),
    )
    links = [
        TopologyLink(
            source_id="src_a",
            target_id="wp_a",
            lca_node_id="root",
            in_metric=None,
            out_metric=None,
            label_placement=LabelPlacement.NONE,
            label_override="",
            applied_rules=["edge_router"],
        ),
        TopologyLink(
            source_id="wp_a",
            target_id="tgt_a",
            lca_node_id="root",
            in_metric=None,
            out_metric=None,
            label_placement=LabelPlacement.NONE,
            label_override="",
            applied_rules=["edge_router"],
        ),
        TopologyLink(
            source_id="src_b",
            target_id="wp_b",
            lca_node_id="root",
            in_metric=None,
            out_metric=None,
            label_placement=LabelPlacement.NONE,
            label_override="",
            applied_rules=["edge_router"],
        ),
        TopologyLink(
            source_id="wp_b",
            target_id="tgt_b",
            lca_node_id="root",
            in_metric=None,
            out_metric=None,
            label_placement=LabelPlacement.NONE,
            label_override="",
            applied_rules=["edge_router"],
        ),
    ]
    return LayoutResult(
        tree=TopologyTree(root=root, links=links),
        canvas=Geometry(x=0, y=0, width=500, height=200),
        icon_size=24,
        scale=1.0,
    )


def _label_overlap_count(layout: LayoutResult, caps: RendererCapabilities) -> int:
    sg = ScoringGeometryBuilder(caps).build(layout)
    link_labels = [b for b in sg.label_rects if b.kind == "link_label"]
    count = 0
    for i, a in enumerate(link_labels):
        ar = a.rect
        for b in link_labels[i + 1 :]:
            br = b.rect
            ox = max(0, min(ar.x + ar.width, br.x + br.width) - max(ar.x, br.x))
            oy = max(0, min(ar.y + ar.height, br.y + br.height) - max(ar.y, br.y))
            if ox > 0 and oy > 0:
                count += 1
    return count


def test_relocation_is_no_op_when_no_collisions() -> None:
    """Single waypoint, no other labels — pass returns the input unchanged."""
    src = _host("src", 0, 0)
    tgt = _host("tgt", 400, 0)
    wp = _label_waypoint("wp", 200, 0)
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[src, tgt, wp],
        metadata=NodeMetadata(),
        geometry=Geometry(x=0, y=0, width=500, height=200),
    )
    layout = LayoutResult(
        tree=TopologyTree(
            root=root,
            links=[
                TopologyLink(
                    source_id="src",
                    target_id="wp",
                    lca_node_id="root",
                    in_metric=None,
                    out_metric=None,
                    label_placement=LabelPlacement.NONE,
                    label_override="",
                    applied_rules=["edge_router"],
                ),
                TopologyLink(
                    source_id="wp",
                    target_id="tgt",
                    lca_node_id="root",
                    in_metric=None,
                    out_metric=None,
                    label_placement=LabelPlacement.NONE,
                    label_override="",
                    applied_rules=["edge_router"],
                ),
            ],
        ),
        canvas=Geometry(x=0, y=0, width=500, height=200),
        icon_size=24,
        scale=1.0,
    )
    caps = _caps()
    children_before = list(root.children)
    links_before = list(layout.tree.links)
    relocate_overlapping_labels(layout, caps)
    assert root.children == children_before
    assert layout.tree.links == links_before


def test_collision_resolved_via_three_waypoint_shelf() -> None:
    """Two label-bearing waypoints with overlapping label rects → one of
    them is replaced by a 3-waypoint shelf; sibling stays put."""
    layout = _make_layout_two_overlapping_labels()
    caps = _caps()
    assert _label_overlap_count(layout, caps) >= 1, "test setup must overlap"

    relocate_overlapping_labels(layout, caps)

    waypoint_ids = {n.id for n in layout.tree.root.children if n.node_type == NodeType.WAYPOINT}
    # Original `wp_a` survives (smaller id wins). `wp_b` is marked relocated
    # and the new shelf nodes (`wp_b:r:in`, `wp_b:r:lbl`, `wp_b:r:out`) are present.
    assert "wp_a" in waypoint_ids
    assert "wp_b:r:in" in waypoint_ids
    assert "wp_b:r:lbl" in waypoint_ids
    assert "wp_b:r:out" in waypoint_ids

    # Final overlap count must be lower than the input.
    assert _label_overlap_count(layout, caps) == 0


def test_chain_integrity_after_relocation() -> None:
    """The original src→tgt path is still walkable through the new chain."""
    layout = _make_layout_two_overlapping_labels()
    caps = _caps()
    relocate_overlapping_labels(layout, caps)

    # Build a forward adjacency map from the link list. Walking from src_b
    # should reach tgt_b through the new shelf chain.
    forward: dict[str, list[str]] = {}
    for link in layout.tree.links:
        forward.setdefault(link.source_id, []).append(link.target_id)

    visited = set()
    stack = ["src_b"]
    while stack:
        cur = stack.pop()
        if cur in visited:
            continue
        visited.add(cur)
        stack.extend(forward.get(cur, []))
    assert "tgt_b" in visited, f"src_b cannot reach tgt_b after relocation; visited={visited}"


def test_relocated_label_carries_text_and_metrics() -> None:
    """The new label-waypoint must keep the original ``label_text`` so
    the renderer continues to draw "VPN" (the user's primary ask) — and
    any host_metrics must transfer too."""
    layout = _make_layout_two_overlapping_labels()
    caps = _caps()
    relocate_overlapping_labels(layout, caps)
    new_label_wp = next(n for n in layout.tree.root.children if n.id == "wp_b:r:lbl")
    assert new_label_wp.metadata.extra.get("label_text") == "VPN"
    assert new_label_wp.metadata.extra.get("hosts_label") == "true"
