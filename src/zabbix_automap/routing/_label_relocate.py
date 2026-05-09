"""F-21 — post-routing label-relocation pass.

The edge routers (gap_fill, lane_track, astar) place each labeled link's
metric/text on the FIRST waypoint of the routed chain. When two parallel
links route through the same area their label-bearing waypoints land
right on top of each other — viewer sees overlapping speed labels and
cannot tell which one belongs to which link (the F-16 ``edge_overlap``
metric helps with line overlap but not with the labels that hang off the
endpoints of the lines).

This pass detects label rectangles that overlap across waypoints owned
by *different* original links, picks one of the colliding waypoints, and
shifts its label to a freshly-inserted "shelf" of three new waypoints:

    src -- W_in -- W_label -- W_out -- ... -- tgt

``W_in`` and ``W_out`` sit on the original chain segment close to the
old label position so the line shape barely changes; ``W_label`` is
offset perpendicular to the segment direction so its label clears the
collision zone. The user-facing trajectory is preserved (per the user
ask: "для максимальной безопасности можно даже 3 waypoint создать,
чтобы не ломать изначальную траекторию").

This module is hooked into ``_SearchContext.evaluate`` so every search
candidate runs the relocation pass after routing — a layout that
already has no collisions pays nothing (single-pass scan).
"""

from __future__ import annotations

from dataclasses import dataclass

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LabelPlacement,
    LayoutResult,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyLink,
)
from zabbix_automap.contracts.scoring import LabelBox
from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder

_SHELF_PULLBACK_PX = 24
_SHELF_PERP_OFFSET_PX = 56
_MAX_RELOCATION_PASSES = 3


def relocate_overlapping_labels(
    layout: LayoutResult, capabilities: RendererCapabilities
) -> LayoutResult:
    """Walk routed waypoints; relocate labels that overlap a sibling label.

    Idempotent in steady state — once labels are spread, subsequent
    invocations find no collisions and return immediately. Bounded at
    ``_MAX_RELOCATION_PASSES`` iterations so a degenerate topology
    can't loop forever.
    """
    builder = ScoringGeometryBuilder(capabilities)
    for _ in range(_MAX_RELOCATION_PASSES):
        sg = builder.build(layout)
        link_labels = [b for b in sg.label_rects if b.kind == "link_label"]
        collisions = _collisions(link_labels)
        if not collisions:
            return layout
        # Process one collision per pass; the rebuild below picks up the
        # next one if any remain. Processing all collisions in a single
        # pass would invalidate the rect cache after the first relocation.
        loser_id = collisions[0]
        if not _relocate_waypoint_label(layout, loser_id):
            return layout
    return layout


def _collisions(labels: list[LabelBox]) -> list[str]:
    """Return owner ids of labels that overlap at least one sibling.

    Ordered by smallest owner id first so the relocation choice is
    deterministic (the search needs reproducible outputs).
    """
    overlapping: set[str] = set()
    for i, a in enumerate(labels):
        for b in labels[i + 1 :]:
            if _rect_overlap(a.rect, b.rect) > 0:
                # Pick the lexicographically larger id as the "loser" —
                # the smaller-id waypoint stays put, its sibling moves.
                # Deterministic and stable across iterations.
                overlapping.add(max(a.owner_id, b.owner_id))
    return sorted(overlapping)


def _rect_overlap(a: Geometry, b: Geometry) -> int:
    ox = max(0, min(a.x + a.width, b.x + b.width) - max(a.x, b.x))
    oy = max(0, min(a.y + a.height, b.y + b.height) - max(a.y, b.y))
    return ox * oy


def _relocate_waypoint_label(layout: LayoutResult, waypoint_id: str) -> bool:
    """Replace the colliding waypoint with a 3-waypoint shelf.

    Returns False if the waypoint can't be relocated (geometry missing,
    chain not found) so the caller can stop the loop.
    """
    nodes = _index_nodes(layout.tree.root)
    target_wp = nodes.get(waypoint_id)
    if target_wp is None or target_wp.geometry is None:
        return False
    chain = _find_chain(layout.tree.links, waypoint_id)
    if chain is None:
        return False
    inbound, outbound = chain
    src_node = nodes.get(inbound.source_id)
    tgt_node = nodes.get(outbound.target_id)
    if src_node is None or tgt_node is None:
        return False
    if src_node.geometry is None or tgt_node.geometry is None:
        return False

    shelf = _shelf_geometry(target_wp, src_node, tgt_node)
    if shelf is None:
        return False
    in_pt, label_pt, out_pt, perp_sign = shelf

    new_in = _silent_waypoint(
        wp_id=f"{waypoint_id}:r:in", x=in_pt[0], y=in_pt[1], parent_extra=target_wp.metadata.extra
    )
    new_label = _label_waypoint(
        wp_id=f"{waypoint_id}:r:lbl",
        x=label_pt[0],
        y=label_pt[1],
        original=target_wp,
    )
    new_out = _silent_waypoint(
        wp_id=f"{waypoint_id}:r:out",
        x=out_pt[0],
        y=out_pt[1],
        parent_extra=target_wp.metadata.extra,
    )
    new_label.metadata.extra["relocated_perp_sign"] = str(perp_sign)
    # Mark the original (now silent) waypoint as bypassed: it is removed
    # from the chain but kept in the tree as a hidden anchor for future
    # passes' provenance lookups. Easier than fully removing it.
    target_wp.metadata.extra["relocated"] = "true"
    target_wp.metadata.extra["hosts_label"] = "false"
    target_wp.metadata.extra.pop("label_text", None)
    target_wp.metadata.host_metrics.clear()

    # Splice new chain into the tree's children + replace inbound/outbound
    # links with the new four-segment chain.
    tree_root = layout.tree.root
    tree_root.children.append(new_in)
    tree_root.children.append(new_label)
    tree_root.children.append(new_out)
    if target_wp in tree_root.children:
        tree_root.children.remove(target_wp)

    new_inbound = _segment(inbound.source_id, new_in.id, parent=inbound)
    seg_in_label = _segment(new_in.id, new_label.id, parent=inbound)
    seg_label_out = _segment(new_label.id, new_out.id, parent=outbound)
    new_outbound = _segment(new_out.id, outbound.target_id, parent=outbound)

    new_links: list[TopologyLink] = []
    for link in layout.tree.links:
        if link is inbound:
            new_links.extend([new_inbound, seg_in_label, seg_label_out, new_outbound])
        elif link is outbound:
            continue  # already replaced above
        else:
            new_links.append(link)
    layout.tree.links = new_links
    return True


def _index_nodes(root: HierarchyNode) -> dict[str, HierarchyNode]:
    out: dict[str, HierarchyNode] = {}

    def _walk(n: HierarchyNode) -> None:
        out[n.id] = n
        for c in n.children:
            _walk(c)

    _walk(root)
    return out


@dataclass(frozen=True)
class _Chain:
    inbound: TopologyLink
    outbound: TopologyLink


def _find_chain(
    links: list[TopologyLink], waypoint_id: str
) -> tuple[TopologyLink, TopologyLink] | None:
    """Return the (inbound, outbound) link pair flanking the waypoint.

    Returns None if the waypoint is not a chain mid-node (e.g. it's a
    chain endpoint or appears multiple times — both shouldn't happen for
    routed chains but we defend against it).
    """
    inbound: TopologyLink | None = None
    outbound: TopologyLink | None = None
    for link in links:
        if link.target_id == waypoint_id:
            if inbound is not None:
                return None  # multiple inbound, ambiguous
            inbound = link
        elif link.source_id == waypoint_id:
            if outbound is not None:
                return None  # multiple outbound, ambiguous
            outbound = link
    if inbound is None or outbound is None:
        return None
    return inbound, outbound


def _shelf_geometry(
    waypoint: HierarchyNode, src: HierarchyNode, tgt: HierarchyNode
) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int], int] | None:
    """Compute (in_point, label_point, out_point, perp_sign) for the shelf.

    The shelf's in/out points sit on the inbound→outbound trajectory at
    ``_SHELF_PULLBACK_PX`` away from the original waypoint center, so the
    line's overall shape stays close to the original. The label point is
    offset perpendicular to that trajectory by ``_SHELF_PERP_OFFSET_PX``.
    Direction sign: perpendicular shift always away from the
    src→tgt line's "concave" side so the bend reads naturally.
    """
    assert waypoint.geometry is not None
    assert src.geometry is not None
    assert tgt.geometry is not None
    wp_cx = waypoint.geometry.x + waypoint.geometry.width // 2
    wp_cy = waypoint.geometry.y + waypoint.geometry.height // 2
    src_cx = src.geometry.x + src.geometry.width // 2
    src_cy = src.geometry.y + src.geometry.height // 2
    tgt_cx = tgt.geometry.x + tgt.geometry.width // 2
    tgt_cy = tgt.geometry.y + tgt.geometry.height // 2
    dx = tgt_cx - src_cx
    dy = tgt_cy - src_cy
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return None
    length = length_sq**0.5
    ux = dx / length
    uy = dy / length
    # Perpendicular: rotate (ux, uy) 90° counterclockwise → (-uy, ux).
    # Sign chosen so the shelf bumps "outward" relative to the src→tgt
    # midpoint vs the original waypoint position. Falls back to +1 when
    # the waypoint sits exactly on the src→tgt line.
    midx = (src_cx + tgt_cx) / 2
    midy = (src_cy + tgt_cy) / 2
    bump_dx = wp_cx - midx
    bump_dy = wp_cy - midy
    bump_dot_perp = bump_dx * (-uy) + bump_dy * ux
    perp_sign = 1 if bump_dot_perp >= 0 else -1
    perp_x = -uy * perp_sign
    perp_y = ux * perp_sign
    in_pt = (
        int(round(wp_cx - ux * _SHELF_PULLBACK_PX)),
        int(round(wp_cy - uy * _SHELF_PULLBACK_PX)),
    )
    out_pt = (
        int(round(wp_cx + ux * _SHELF_PULLBACK_PX)),
        int(round(wp_cy + uy * _SHELF_PULLBACK_PX)),
    )
    label_pt = (
        int(round(wp_cx + perp_x * _SHELF_PERP_OFFSET_PX)),
        int(round(wp_cy + perp_y * _SHELF_PERP_OFFSET_PX)),
    )
    return in_pt, label_pt, out_pt, perp_sign


def _silent_waypoint(*, wp_id: str, x: int, y: int, parent_extra: dict[str, str]) -> HierarchyNode:
    return HierarchyNode(
        id=wp_id,
        label="",
        node_type=NodeType.WAYPOINT,
        geometry=Geometry(x=x - 12, y=y - 12, width=24, height=24),
        metadata=NodeMetadata(
            kind="waypoint",
            applied_rules=["edge_router", "label_relocate"],
            extra={
                "original_link": parent_extra.get("original_link", ""),
                "hosts_label": "false",
            },
        ),
    )


def _label_waypoint(*, wp_id: str, x: int, y: int, original: HierarchyNode) -> HierarchyNode:
    label_text = original.metadata.extra.get("label_text", "")
    extra: dict[str, str] = {
        "original_link": original.metadata.extra.get("original_link", ""),
        "hosts_label": "true",
    }
    if label_text:
        extra["label_text"] = label_text
    wp = HierarchyNode(
        id=wp_id,
        label="",
        node_type=NodeType.WAYPOINT,
        geometry=Geometry(x=x - 12, y=y - 12, width=24, height=24),
        metadata=NodeMetadata(
            kind="waypoint",
            applied_rules=["edge_router", "label_relocate"],
            extra=extra,
        ),
    )
    for k, v in original.metadata.host_metrics.items():
        wp.metadata.host_metrics[k] = v
    return wp


def _segment(src: str, tgt: str, *, parent: TopologyLink) -> TopologyLink:
    return TopologyLink(
        source_id=src,
        target_id=tgt,
        lca_node_id=parent.lca_node_id,
        in_metric=None,
        out_metric=None,
        label_placement=LabelPlacement.NONE,
        label_override="",
        applied_rules=[*parent.applied_rules, "label_relocate"],
    )
