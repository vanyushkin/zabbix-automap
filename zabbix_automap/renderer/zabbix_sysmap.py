from __future__ import annotations

import logging
from typing import Any

from zabbix_utils import ZabbixAPI  # type: ignore[import-untyped]

from zabbix_automap.config.schema import LayoutConfig, MapConfig
from zabbix_automap.models import HierarchyNode, HierarchyTree, TopologyLink

logger = logging.getLogger(__name__)

# Zabbix sysmap element type constants
SELEM_HOST = 0
SELEM_MAP = 1
SELEM_IMAGE = 3

SHAPE_RECT = 0


class ZabbixSysmapRenderer:
    def __init__(
        self,
        zapi: ZabbixAPI,
        map_cfg: MapConfig,
        layout_cfg: LayoutConfig,
        dry_run: bool = False,
    ) -> None:
        self._zapi = zapi
        self._map_cfg = map_cfg
        self._layout_cfg = layout_cfg
        self._dry_run = dry_run
        self._elem_counter = 0

    # ------------------------------------------------------------------ helpers

    def _next_elem_id(self) -> str:
        self._elem_counter += 1
        return str(self._elem_counter)

    def _upsert_sysmap(self, name: str, payload: dict[str, Any]) -> str:
        """Create or update sysmap by name. Returns sysmapid."""
        if self._dry_run:
            logger.info("[dry-run] would upsert sysmap %r", name)
            return "0"
        existing: list[dict[str, Any]] = self._zapi.map.get(
            filter={"name": name}, output=["sysmapid"]
        )
        if existing:
            sysmapid = str(existing[0]["sysmapid"])
            self._zapi.map.update({"sysmapid": sysmapid, **payload})
            return sysmapid
        result: dict[str, Any] = self._zapi.map.create(payload)
        return result["sysmapids"][0]  # type: ignore[no-any-return] # zabbix-utils is untyped

    def _link_label(self, link: TopologyLink) -> str:
        if not link.in_item_id or not link.out_item_id:
            return ""
        return f"↑{{?last(,{link.in_item_id},)}} ↓{{?last(,{link.out_item_id},)}}"

    # ------------------------------------------------------------------ global map

    def _collect_all_nodes(self, root: HierarchyNode) -> list[HierarchyNode]:
        result: list[HierarchyNode] = []
        stack = [root]
        while stack:
            node = stack.pop()
            result.append(node)
            stack.extend(node.children)
        return result

    def _build_global_elements(
        self, tree: HierarchyTree
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        """Return (elements, links, shapes) for global map."""
        self._elem_counter = 0
        elements: list[dict[str, Any]] = []
        shapes: list[dict[str, Any]] = []
        node_to_elem_id: dict[str, str] = {}

        all_nodes = self._collect_all_nodes(tree.root)

        for node in all_nodes:
            if node.node_type == "container" and node.id != "root":
                shapes.append(
                    {
                        "type": SHAPE_RECT,
                        "x": node.x,
                        "y": node.y,
                        "width": node.width,
                        "height": node.height,
                        "text": node.label,
                        "border_type": 1,
                        "background_color": "EAF4FF",
                        "border_color": "5A8AC6",
                        "font_size": 12,
                        "zindex": 0,
                    }
                )

        for node in all_nodes:
            if node.node_type in ("host", "gateway"):
                raw_host = node.metadata.get("raw_host")
                elem_id = self._next_elem_id()
                node_to_elem_id[node.id] = elem_id
                elem: dict[str, Any] = {
                    "selementid": elem_id,
                    "selementtype": SELEM_HOST,
                    "x": node.x,
                    "y": node.y,
                    "label": node.label,
                    "elements": [],
                }
                if raw_host is not None:
                    elem["elements"] = [{"hostid": raw_host.host_id}]  # type: ignore[attr-defined]
                elements.append(elem)
            elif node.node_type == "internet":
                elem_id = self._next_elem_id()
                node_to_elem_id[node.id] = elem_id
                elements.append(
                    {
                        "selementid": elem_id,
                        "selementtype": SELEM_IMAGE,
                        "x": node.x,
                        "y": node.y,
                        "label": "Internet",
                        "elements": [],
                    }
                )

        link_payloads: list[dict[str, Any]] = []
        for link in tree.links:
            src = node_to_elem_id.get(link.source_id)
            tgt = node_to_elem_id.get(link.target_id)
            if src and tgt:
                link_payloads.append(
                    {
                        "selementid1": src,
                        "selementid2": tgt,
                        "label": self._link_label(link),
                    }
                )

        return elements, link_payloads, shapes

    def render_global(self, tree: HierarchyTree) -> None:
        _compute_layout_if_needed(tree, self._layout_cfg)
        elements, links, shapes = self._build_global_elements(tree)
        payload: dict[str, Any] = {
            "name": self._map_cfg.global_map_name,
            "width": self._map_cfg.width,
            "height": self._map_cfg.height,
            "elements": elements,
            "links": links,
            "shapes": shapes,
        }
        self._upsert_sysmap(self._map_cfg.global_map_name, payload)
        logger.info(
            "Global map %r rendered (%d elements)",
            self._map_cfg.global_map_name,
            len(elements),
        )

    # ------------------------------------------------------------------ hierarchical maps

    def render_hierarchical(self, tree: HierarchyTree) -> None:
        _compute_layout_if_needed(tree, self._layout_cfg)
        child_sysmapids = self._render_node_recursive(tree.root, tree)
        self._render_level_map(
            name=self._map_cfg.root_name,
            node=tree.root,
            links=tree.links,
            child_sysmapids=child_sysmapids,
        )

    def _render_node_recursive(self, node: HierarchyNode, tree: HierarchyTree) -> dict[str, str]:
        """Recursively create sub-maps. Returns {node_id: sysmapid}."""
        result: dict[str, str] = {}
        for child in node.children:
            if child.node_type == "container":
                child_ids = self._render_node_recursive(child, tree)
                result.update(child_ids)
                map_name = self._sub_map_name(child)
                sysmapid = self._render_level_map(
                    name=map_name,
                    node=child,
                    links=tree.links,
                    child_sysmapids=result,
                )
                result[child.id] = sysmapid
        return result

    def _sub_map_name(self, node: HierarchyNode) -> str:
        parts = node.id.removeprefix("root/").split("/")
        return f"{self._map_cfg.name_prefix}: {' / '.join(parts)}"

    def _render_level_map(
        self,
        name: str,
        node: HierarchyNode,
        links: list[TopologyLink],
        child_sysmapids: dict[str, str],
    ) -> str:
        self._elem_counter = 0
        elements: list[dict[str, Any]] = []
        shapes: list[dict[str, Any]] = []
        node_to_elem_id: dict[str, str] = {}

        for child in node.children:
            elem_id = self._next_elem_id()
            node_to_elem_id[child.id] = elem_id

            if child.node_type == "container":
                sysmapid = child_sysmapids.get(child.id, "")
                elements.append(
                    {
                        "selementid": elem_id,
                        "selementtype": SELEM_MAP,
                        "x": child.x,
                        "y": child.y,
                        "width": child.width,
                        "height": child.height,
                        "label": child.label,
                        "elements": [{"sysmapid": sysmapid}] if sysmapid else [],
                    }
                )
                shapes.append(
                    {
                        "type": SHAPE_RECT,
                        "x": child.x,
                        "y": child.y,
                        "width": child.width,
                        "height": child.height,
                        "text": "",
                        "border_type": 1,
                        "background_color": "EAF4FF",
                        "border_color": "5A8AC6",
                        "zindex": 0,
                        "font_size": 12,
                    }
                )
            elif child.node_type in ("host", "gateway"):
                raw_host = child.metadata.get("raw_host")
                elem: dict[str, Any] = {
                    "selementid": elem_id,
                    "selementtype": SELEM_HOST,
                    "x": child.x,
                    "y": child.y,
                    "label": child.label,
                    "elements": [],
                }
                if raw_host is not None:
                    elem["elements"] = [{"hostid": raw_host.host_id}]  # type: ignore[attr-defined]
                elements.append(elem)
            elif child.node_type == "internet":
                elements.append(
                    {
                        "selementid": elem_id,
                        "selementtype": SELEM_IMAGE,
                        "x": child.x,
                        "y": child.y,
                        "label": "Internet",
                        "elements": [],
                    }
                )

        link_payloads: list[dict[str, Any]] = []
        for link in links:
            if link.lca_node_id != node.id:
                continue
            src = node_to_elem_id.get(link.source_id)
            tgt = node_to_elem_id.get(link.target_id)
            if src and tgt:
                link_payloads.append(
                    {
                        "selementid1": src,
                        "selementid2": tgt,
                        "label": self._link_label(link),
                    }
                )

        payload: dict[str, Any] = {
            "name": name,
            "width": self._map_cfg.width,
            "height": self._map_cfg.height,
            "elements": elements,
            "links": link_payloads,
            "shapes": shapes,
        }
        sysmapid = self._upsert_sysmap(name, payload)
        logger.info("Map %r rendered (%d elements)", name, len(elements))
        return sysmapid


def _compute_layout_if_needed(tree: HierarchyTree, cfg: LayoutConfig) -> None:
    """Run layout if root has no computed size yet."""
    from zabbix_automap.layout.engine import compute_layout

    if tree.root.width == 0:
        compute_layout(tree, cfg)
