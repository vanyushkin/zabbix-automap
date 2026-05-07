from __future__ import annotations

import logging
from typing import Any, cast

from zabbix_utils import ZabbixAPI

from zabbix_automap.config.schema import LayoutConfig, MapConfig
from zabbix_automap.layout.adaptive import AdaptiveResult, best_icon_size
from zabbix_automap.models import HierarchyNode, HierarchyTree, RawHost, TopologyLink

logger = logging.getLogger(__name__)

# Zabbix 7.x sysmap element type constants
SELEM_HOST = 0
SELEM_MAP = 1
SELEM_IMAGE = 4  # standalone icon/image element (was 3 in older Zabbix)

SHAPE_RECT = 0

# Default icon name bases from the standard Zabbix image library
_ICON_BASES: dict[str, str] = {
    "host": "Server",
    "gateway": "Router",
    "internet": "Cloud",
}
_ICON_FALLBACK = "149"  # Server_(48) hardcoded ID as last resort


def _icon_name(role: str, size: int) -> str:
    return f"{_ICON_BASES[role]}_({size})"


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
        self._icon_cache: dict[tuple[str, int], str] = {}
        # itemid → (technical_hostname, resolved_key_)
        self._item_ref_cache: dict[str, tuple[str, str]] = {}

    # ------------------------------------------------------------------ helpers

    def _next_elem_id(self) -> str:
        self._elem_counter += 1
        return str(self._elem_counter)

    def _icon_id(self, role: str, size: int) -> str:
        """Return Zabbix imageid for the given role and icon size. Cached after first call."""
        if self._dry_run:
            return "0"
        key = (role, size)
        if key not in self._icon_cache:
            images: list[dict[str, Any]] = self._zapi.image.get(
                filter={"name": _icon_name(role, size), "imagetype": 1}, output=["imageid"]
            )
            self._icon_cache[key] = str(images[0]["imageid"]) if images else _ICON_FALLBACK
        return self._icon_cache[key]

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
        return str(result["sysmapids"][0])  # zabbix-utils is untyped

    def _item_ref(self, item_id: str) -> tuple[str, str]:
        """Return (technical_hostname, key_) for item_id. Cached."""
        if item_id not in self._item_ref_cache:
            items: list[dict[str, Any]] = self._zapi.item.get(
                itemids=[item_id],
                output=["key_"],
                selectHosts=["host"],
            )
            if items and items[0].get("hosts"):
                self._item_ref_cache[item_id] = (
                    items[0]["hosts"][0]["host"],
                    items[0]["key_"],
                )
            else:
                self._item_ref_cache[item_id] = ("", "")
        return self._item_ref_cache[item_id]

    def _speed_label(self, in_id: str, out_id: str) -> str:
        """Return a speed expression line for embedding in a host element label."""
        if not in_id or not out_id or self._dry_run:
            return ""
        in_host, in_key = self._item_ref(in_id)
        out_host, out_key = self._item_ref(out_id)
        if not in_host or not out_host:
            return ""
        return f"↑{{?last(/{in_host}/{in_key})}} ↓{{?last(/{out_host}/{out_key})}}"

    def _link_label(self, link: TopologyLink) -> str:
        if not link.label_on_link or not link.in_item_id or not link.out_item_id or self._dry_run:
            return ""
        in_host, in_key = self._item_ref(link.in_item_id)
        out_host, out_key = self._item_ref(link.out_item_id)
        if not in_host or not out_host:
            return ""
        return f"↑{{?last(/{in_host}/{in_key})}} ↓{{?last(/{out_host}/{out_key})}}"

    def _sx(self, val: int, origin: int, scale: float) -> int:
        return int((val - origin) * scale)

    def _sw(self, val: int, scale: float) -> int:
        return max(1, int(val * scale))

    def _host_elem(
        self,
        elem_id: str,
        node: HierarchyNode,
        ox: int,
        oy: int,
        scale: float,
        icon_size: int,
    ) -> dict[str, Any]:
        raw_host = cast(RawHost | None, node.metadata.get("raw_host"))
        role = "gateway" if node.node_type == "gateway" else "host"
        label = node.label
        if raw_host is not None and not raw_host.is_gateway:
            speed = self._speed_label(raw_host.link_in_item_id, raw_host.link_out_item_id)
            if speed:
                label = f"{label}\n{speed}"
        elem: dict[str, Any] = {
            "selementid": elem_id,
            "elementtype": SELEM_HOST,
            "iconid_off": self._icon_id(role, icon_size),
            "x": self._sx(node.x, ox, scale),
            "y": self._sx(node.y, oy, scale),
            "label": label,
            "elements": [],
        }
        if raw_host is not None:
            elem["elements"] = [{"hostid": raw_host.host_id}]
        return elem

    def _internet_elem(
        self,
        elem_id: str,
        node: HierarchyNode,
        ox: int,
        oy: int,
        scale: float,
        icon_size: int,
    ) -> dict[str, Any]:
        return {
            "selementid": elem_id,
            "elementtype": SELEM_IMAGE,
            "iconid_off": self._icon_id("internet", icon_size),
            "x": self._sx(node.x, ox, scale),
            "y": self._sx(node.y, oy, scale),
            "label": "Internet",
        }

    def _localnet_elem(
        self,
        elem_id: str,
        node: HierarchyNode,
        ox: int,
        oy: int,
        scale: float,
        icon_size: int,
    ) -> dict[str, Any]:
        return {
            "selementid": elem_id,
            "elementtype": SELEM_IMAGE,
            "iconid_off": self._icon_id("internet", icon_size),
            "x": self._sx(node.x, ox, scale),
            "y": self._sx(node.y, oy, scale),
            "label": node.label,
        }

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
        self, tree: HierarchyTree, result: AdaptiveResult
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        """Return (elements, links, shapes) for global map."""
        self._elem_counter = 0
        elements: list[dict[str, Any]] = []
        shapes: list[dict[str, Any]] = []
        node_to_elem_id: dict[str, str] = {}

        scale = result.scale
        ox, oy = tree.root.x, tree.root.y

        all_nodes = self._collect_all_nodes(tree.root)

        for node in all_nodes:
            if node.node_type == "container" and node.id != "root":
                shapes.append(
                    {
                        "type": SHAPE_RECT,
                        "x": self._sx(node.x, ox, scale),
                        "y": self._sx(node.y, oy, scale),
                        "width": self._sw(node.width, scale),
                        "height": self._sw(node.height, scale),
                        "text": node.label,
                        "text_valign": 1,  # 1=top in Zabbix 7 (0=middle default)
                        "text_halign": 1,  # 1=left
                        "border_type": 1,
                        "background_color": "EAF4FF",
                        "border_color": "5A8AC6",
                        "font_size": 12,
                        "zindex": 0,
                    }
                )

        # Build ref→original map so ref-sourced links resolve on the global map
        ref_to_original: dict[str, str] = {}
        for node in all_nodes:
            source_id = str(node.metadata.get("source_node_id", ""))
            if source_id:
                ref_to_original[node.id] = source_id

        for node in all_nodes:
            if node.metadata.get("is_ref"):
                continue
            if node.node_type in ("host", "gateway"):
                elem_id = self._next_elem_id()
                node_to_elem_id[node.id] = elem_id
                elements.append(self._host_elem(elem_id, node, ox, oy, scale, result.host_size))
            elif node.node_type == "internet":
                elem_id = self._next_elem_id()
                node_to_elem_id[node.id] = elem_id
                elements.append(self._internet_elem(elem_id, node, ox, oy, scale, result.host_size))
            elif node.node_type == "localnet":
                elem_id = self._next_elem_id()
                node_to_elem_id[node.id] = elem_id
                elements.append(self._localnet_elem(elem_id, node, ox, oy, scale, result.host_size))

        link_payloads: list[dict[str, Any]] = []
        for link in tree.links:
            src = node_to_elem_id.get(ref_to_original.get(link.source_id, link.source_id))
            tgt = node_to_elem_id.get(ref_to_original.get(link.target_id, link.target_id))
            if src and tgt:
                link_payloads.append(
                    {
                        "selementid1": src,
                        "selementid2": tgt,
                        "label": self._link_label(link),
                    }
                )

        return elements, link_payloads, shapes

    def render_global(self, tree: HierarchyTree, result: AdaptiveResult) -> None:
        elements, links, shapes = self._build_global_elements(tree, result)
        payload: dict[str, Any] = {
            "name": self._map_cfg.global_map_name,
            "width": result.map_width,
            "height": result.map_height,
            "label_type": 0,
            "selements": elements,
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

    def render_hierarchical(self, tree: HierarchyTree, result: AdaptiveResult) -> None:
        child_sysmapids = self._render_node_recursive(tree.root, tree, result)
        self._render_level_map(
            name=self._map_cfg.root_name,
            node=tree.root,
            links=tree.links,
            child_sysmapids=child_sysmapids,
            result=result,
        )

    def _render_node_recursive(
        self, node: HierarchyNode, tree: HierarchyTree, result: AdaptiveResult
    ) -> dict[str, str]:
        """Recursively create sub-maps. Returns {node_id: sysmapid}."""
        node_map: dict[str, str] = {}
        for child in node.children:
            if child.node_type == "container":
                child_ids = self._render_node_recursive(child, tree, result)
                node_map.update(child_ids)
                map_name = self._sub_map_name(child)
                sysmapid = self._render_level_map(
                    name=map_name,
                    node=child,
                    links=tree.links,
                    child_sysmapids=node_map,
                    result=result,
                )
                node_map[child.id] = sysmapid
        return node_map

    def _sub_map_name(self, node: HierarchyNode) -> str:
        parts = node.id.removeprefix("root/").split("/")
        return f"{self._map_cfg.name_prefix}: {' / '.join(parts)}"

    def _render_level_map(
        self,
        name: str,
        node: HierarchyNode,
        links: list[TopologyLink],
        child_sysmapids: dict[str, str],
        result: AdaptiveResult,
    ) -> str:
        self._elem_counter = 0
        elements: list[dict[str, Any]] = []
        shapes: list[dict[str, Any]] = []
        node_to_elem_id: dict[str, str] = {}

        if self._map_cfg.auto_size:
            eff_w, eff_h = node.width, node.height
            local_scale = 1.0
        else:
            eff_w, eff_h = self._map_cfg.width, self._map_cfg.height
            local_scale = min(eff_w / node.width, eff_h / node.height)
        ox, oy = node.x, node.y
        cell_px = (result.host_size + self._layout_cfg.padding) * local_scale
        icon_size = best_icon_size(cell_px)

        for child in node.children:
            elem_id = self._next_elem_id()
            node_to_elem_id[child.id] = elem_id

            if child.node_type == "container":
                sysmapid = child_sysmapids.get(child.id, "")
                elements.append(
                    {
                        "selementid": elem_id,
                        "elementtype": SELEM_MAP,
                        "iconid_off": self._icon_id("host", icon_size),
                        "x": self._sx(child.x, ox, local_scale),
                        "y": self._sx(child.y, oy, local_scale),
                        "width": self._sw(child.width, local_scale),
                        "height": self._sw(child.height, local_scale),
                        "label": "",
                        "elements": [{"sysmapid": sysmapid}] if sysmapid else [],
                    }
                )
                shapes.append(
                    {
                        "type": SHAPE_RECT,
                        "x": self._sx(child.x, ox, local_scale),
                        "y": self._sx(child.y, oy, local_scale),
                        "width": self._sw(child.width, local_scale),
                        "height": self._sw(child.height, local_scale),
                        "text": child.label,
                        "text_valign": 1,  # 1=top in Zabbix 7
                        "text_halign": 0,  # 0=center; avoids SELEM_MAP icon at top-left
                        "border_type": 1,
                        "background_color": "EAF4FF",
                        "border_color": "5A8AC6",
                        "zindex": 0,
                        "font_size": 12,
                    }
                )
            elif child.node_type in ("host", "gateway"):
                elements.append(self._host_elem(elem_id, child, ox, oy, local_scale, icon_size))
            elif child.node_type == "internet":
                elements.append(self._internet_elem(elem_id, child, ox, oy, local_scale, icon_size))
            elif child.node_type == "localnet":
                elements.append(self._localnet_elem(elem_id, child, ox, oy, local_scale, icon_size))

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
            "width": eff_w,
            "height": eff_h,
            "label_type": 0,
            "selements": elements,
            "links": link_payloads,
            "shapes": shapes,
        }
        sysmapid = self._upsert_sysmap(name, payload)
        logger.info("Map %r rendered (%d elements)", name, len(elements))
        return sysmapid
