"""Materialise scoring geometry from LayoutResult.

Walks the tree, computes label bounding rects from RendererCapabilities
font metrics, and emits a ScoringGeometry the GeometryScorer can read.
Closes finding F-2 by giving the scorer access to label rects that are
not part of LayoutResult.
"""

from __future__ import annotations

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LayoutResult,
    NodeType,
    RendererCapabilities,
)
from zabbix_automap.contracts.scoring import LabelBox, ScoringGeometry

_LEAF_TYPES = frozenset(
    {
        NodeType.HOST,
        NodeType.GATEWAY,
        NodeType.INTERNET,
        NodeType.LOCALNET,
        NodeType.REFERENCE,
    }
)


def _label_band_for(node_type: NodeType, caps: RendererCapabilities) -> int:
    """F-22: pick the dead-zone height per leaf type.

    HOST is the densest (4-line label band) so it gets the full
    ``label_below_icon_px`` plus space for any firing trigger rows.
    Each trigger row is ``font_char_px * 2`` tall. Gateways carry
    name + IP (2 lines) so 40 px is enough. Cloud-style icons
    (INTERNET, LOCALNET) and reference nodes carry a single-line label
    so 24 px clears the text without inflating the surrounding cell.
    """
    line_h = caps.font_char_px * 2
    if node_type == NodeType.HOST:
        return caps.label_below_icon_px + caps.max_visible_trigger_rows * line_h
    if node_type == NodeType.GATEWAY:
        return caps.label_below_gateway_px
    if node_type in (NodeType.INTERNET, NodeType.LOCALNET):
        return caps.label_below_cloud_px
    return caps.label_below_reference_px


class ScoringGeometryBuilder:
    """Materialises a ``ScoringGeometry`` from a ``LayoutResult`` for the scorer."""

    def __init__(self, caps: RendererCapabilities) -> None:
        self._caps = caps

    def build(self, layout: LayoutResult) -> ScoringGeometry:
        """Walk ``layout`` and return its icon/label/polyline geometry bundle."""
        icons: list[Geometry] = []
        labels: list[LabelBox] = []
        containers: list[Geometry] = []
        qualifying: list[Geometry] = []
        parent_children: list[tuple[Geometry, tuple[Geometry, ...]]] = []
        self._walk(layout.tree.root, icons, labels, containers, qualifying, parent_children)
        polylines = self._extract_polylines(layout)
        return ScoringGeometry(
            icon_rects=tuple(icons),
            label_rects=tuple(labels),
            polylines=polylines,
            canvas_width=layout.canvas.width,
            canvas_height=layout.canvas.height,
            container_rects=tuple(containers),
            aspect_qualifying_container_rects=tuple(qualifying),
            parent_children_rects=tuple(parent_children),
            layout_scale=layout.scale,  # G5: carry scale for scale_below_floor metric
        )

    def _walk(
        self,
        node: HierarchyNode,
        icons: list[Geometry],
        labels: list[LabelBox],
        containers: list[Geometry],
        qualifying: list[Geometry],
        parent_children: list[tuple[Geometry, tuple[Geometry, ...]]],
    ) -> None:
        if node.geometry is None:
            return
        if node.node_type in _LEAF_TYPES:
            icons.append(node.geometry)
            labels.append(self._host_label(node))
        elif node.node_type == NodeType.CONTAINER and node.id != "root":
            labels.append(self._container_label(node))
            containers.append(node.geometry)
            if len(node.children) >= 2:
                qualifying.append(node.geometry)
                # C2: collect direct-child geometries for per-parent fill scoring.
                child_geoms = tuple(c.geometry for c in node.children if c.geometry is not None)
                parent_children.append((node.geometry, child_geoms))
        elif node.node_type == NodeType.WAYPOINT:
            wp_label = self._waypoint_label(node)
            if wp_label is not None:
                labels.append(wp_label)
        for child in node.children:
            self._walk(child, icons, labels, containers, qualifying, parent_children)

    def _host_label(self, node: HierarchyNode) -> LabelBox:
        assert node.geometry is not None
        lines = node.label.split("\n")
        w = max(len(line) * self._caps.font_char_px for line in lines)
        rect = Geometry(
            x=node.geometry.x + (node.geometry.width - w) // 2,
            y=node.geometry.y + node.geometry.height,
            width=w,
            height=_label_band_for(node.node_type, self._caps),
        )
        return LabelBox(rect=rect, kind="host_label", owner_id=node.id)

    def _waypoint_label(self, node: HierarchyNode) -> LabelBox | None:
        """F-18: scoring rect for a waypoint that hosts a link label.

        The route migrates the link's label_text + in/out metrics onto the
        first waypoint of the chain (see ``AStarRoutingStrategy.
        _migrate_label_to_waypoint`` and the gap_fill counterpart). All
        other waypoints carry no label, so we skip them.

        Width estimate uses a worst-case 14-char metric line ("↑999.99 Mbps")
        because the actual rendered value is dynamic (Zabbix substitutes a
        macro at view time). Underestimating width would let the search
        believe two labels don't overlap when in production they will.
        """
        assert node.geometry is not None
        label_text = node.metadata.extra.get("label_text", "")
        has_metrics = bool(node.metadata.host_metrics)
        if not label_text and not has_metrics:
            return None
        lines: list[str] = []
        if label_text:
            lines.append(label_text)
        if has_metrics:
            lines.append("↑999.99 Mbps")
            lines.append("↓999.99 Mbps")
        w = max(len(line) * self._caps.font_char_px for line in lines)
        line_h = self._caps.font_char_px * 2
        h = max(1, len(lines)) * line_h
        rect = Geometry(
            x=node.geometry.x + (node.geometry.width - w) // 2,
            y=node.geometry.y + node.geometry.height,
            width=w,
            height=h,
        )
        return LabelBox(rect=rect, kind="link_label", owner_id=node.id)

    def _container_label(self, node: HierarchyNode) -> LabelBox:
        assert node.geometry is not None
        rect = Geometry(
            x=node.geometry.x,
            y=node.geometry.y,
            width=node.geometry.width,
            height=self._caps.container_label_px,
        )
        return LabelBox(rect=rect, kind="container_label", owner_id=node.id)

    def _extract_polylines(
        self,
        layout: LayoutResult,
    ) -> tuple[tuple[tuple[int, int], ...], ...]:
        polys: list[tuple[tuple[int, int], ...]] = []
        # Look up node geometry by id once
        coords: dict[str, tuple[int, int]] = {}

        def _collect(n: HierarchyNode) -> None:
            if n.geometry is not None:
                coords[n.id] = (
                    n.geometry.x + n.geometry.width // 2,
                    n.geometry.y + n.geometry.height // 2,
                )
            for c in n.children:
                _collect(c)

        _collect(layout.tree.root)

        for link in layout.tree.links:
            src = coords.get(link.source_id)
            tgt = coords.get(link.target_id)
            if src is None or tgt is None:
                continue
            polys.append((src, tgt))
        return tuple(polys)
