"""Zabbix sysmap MapRenderer adapter.

Idempotent upsert + safe cleanup + capability declaration. Translates a
``RenderPlan`` (typed RenderPolicy output) into the Zabbix sysmap API
payload — selements, links, shapes — and applies it through ``map.update``
or ``map.create`` keyed by name.

The translation is flat: every container in the tree (except the synthetic
root) becomes a ``SHAPE_RECT`` shape, every leaf node (host, gateway,
internet, localnet, reference) becomes a ``selement``. ``RenderPolicy``
stores icon names (e.g. ``"Server"``) on each ``ElementVisual``; this
adapter resolves those names to Zabbix imageids via a single ``image.get``
prefetch performed at construction time.
"""

from __future__ import annotations

import base64
import logging
import string
from collections.abc import Callable, Iterator
from typing import Any

from zabbix_utils import ZabbixAPI
from zabbix_utils.exceptions import APIRequestError, ProcessingError

from zabbix_automap.contracts import (
    CleanupReport,
    ElementVisual,
    Geometry,
    HierarchyNode,
    LinkVisual,
    NodeType,
    RenderedMap,
    RendererCapabilities,
    RenderPlan,
)
from zabbix_automap.renderers._assets import (
    BASTION_IMAGE_NAME,
    PROXY_IMAGE_NAME,
    RDP_IMAGE_NAME,
    ROLE_ICON_SIZES,
    WAYPOINT_IMAGE_NAME,
    WAYPOINT_SIZES,
    bastion_png_bytes,
    proxy_png_bytes,
    rdp_png_bytes,
    waypoint_png_bytes,
)

logger = logging.getLogger(__name__)

# Zabbix 7.x sysmap element type constants
SELEM_HOST = 0
SELEM_IMAGE = 4  # standalone icon/image element

SHAPE_RECT = 0

# Last-resort fallback imageid: "Server_(48)" in stock Zabbix 7.x. Used only
# when Zabbix has no image whose name matches "<icon>_(<size>)" or "<icon>"
# (a misconfigured or stripped-down image set). A warning is logged so the
# operator can correct the icon library.
_ICON_FALLBACK_IMAGEID = "149"

_DEFAULT_CONTAINER_BG = "EAF4FF"
_DEFAULT_CONTAINER_BORDER = "5A8AC6"

# Generators for the three role icons (parallel arrays so the upload loop
# is straightforward).
_ROLE_ICON_GENERATORS: tuple[tuple[str, Callable[[int], bytes]], ...] = (
    (PROXY_IMAGE_NAME, proxy_png_bytes),
    (RDP_IMAGE_NAME, rdp_png_bytes),
    (BASTION_IMAGE_NAME, bastion_png_bytes),
)


class RenderError(RuntimeError):
    """Raised when a RenderPlan cannot be applied to the target."""


class ZabbixSysmapRenderer:
    """``MapRenderer`` for Zabbix sysmaps.

    Idempotent upsert via ``map.create``/``map.update`` keyed by name, safe
    cleanup via the description marker, image resolution via ``image.get``.
    """

    name: str = "zabbix_sysmap"

    def __init__(
        self,
        zapi: ZabbixAPI,
        automap_name_prefix: str = "automap-",
        automap_description_marker: str = "[automap-managed]",
    ) -> None:
        self._zapi = zapi
        self._name_prefix = automap_name_prefix
        self._marker = automap_description_marker
        self._image_index: dict[str, list[tuple[int, str]]] = self._prefetch_images()
        self._waypoint_image_ensured: bool = False
        self._role_icons_ensured: bool = False

    def _prefetch_images(self) -> dict[str, list[tuple[int, str]]]:
        """Fetch every icon image once. Index by base name -> sorted [(size, imageid)].

        The base name is the part before ``_(<size>)`` in the image name.
        Images without the ``_(<size>)`` suffix are indexed at size 0 and
        used only as last-resort fallbacks for that base name.
        """
        images: list[dict[str, Any]] = self._zapi.image.get(
            filter={"imagetype": 1}, output=["imageid", "name"]
        )
        index: dict[str, list[tuple[int, str]]] = {}
        for img in images:
            name = str(img["name"])
            base, size = self._split_icon_name(name)
            index.setdefault(base, []).append((size, str(img["imageid"])))
        for entries in index.values():
            entries.sort(key=lambda t: t[0])
        return index

    @staticmethod
    def _split_icon_name(name: str) -> tuple[str, int]:
        """Split ``"Cloud_(64)"`` into ``("Cloud", 64)``; bare names return size 0."""
        if "_(" in name and name.endswith(")"):
            head, _, tail = name.rpartition("_(")
            try:
                return head, int(tail[:-1])
            except ValueError:
                return name, 0
        return name, 0

    def _ensure_waypoint_image(self) -> None:
        """Idempotently upload the ``Automap_Waypoint`` PNG variants.

        Cached on the instance via ``_waypoint_image_ensured``: only runs once
        per renderer life. Sizes already present in Zabbix don't trigger a
        new ``image.create``. Called at the start of :meth:`render` so each
        pipeline invocation pays at most one round-trip per missing variant.
        """
        if getattr(self, "_waypoint_image_ensured", False):
            return
        for size in WAYPOINT_SIZES:
            name = f"{WAYPOINT_IMAGE_NAME}_({size})"
            existing = self._zapi.image.get(filter={"name": name})
            if existing:
                continue
            self._zapi.image.create(
                {
                    "name": name,
                    "imagetype": 1,
                    "image": base64.b64encode(waypoint_png_bytes(size)).decode("ascii"),
                }
            )
        self._waypoint_image_ensured = True

    def _ensure_role_icons(self) -> None:
        """Idempotently upload the proxy/rdp/bastion role icon PNGs.

        Cached on the instance via ``_role_icons_ensured``: only runs once
        per renderer life. Existing names are skipped via a single bulk
        ``image.get`` call (more efficient than 15 individual lookups).
        Called at the start of :meth:`render`.
        """
        if self._role_icons_ensured:
            return
        expected_names = [
            f"{base_name}_({size})"
            for base_name, _ in _ROLE_ICON_GENERATORS
            for size in ROLE_ICON_SIZES
        ]
        existing_names: set[str] = {
            img["name"]
            for img in self._zapi.image.get(
                filter={"name": expected_names},
                output=["name"],
            )
        }
        for base_name, gen in _ROLE_ICON_GENERATORS:
            for size in ROLE_ICON_SIZES:
                name = f"{base_name}_({size})"
                if name in existing_names:
                    continue
                self._zapi.image.create(
                    {
                        "name": name,
                        "imagetype": 1,
                        "image": base64.b64encode(gen(size)).decode("ascii"),
                    }
                )
        self._role_icons_ensured = True

    def render(self, plan: RenderPlan) -> RenderedMap:
        """Upsert ``plan`` as a Zabbix sysmap (selements + links + shapes); idempotent by name."""
        # ``_image_index`` is built once in ``__init__`` from the pre-existing
        # Zabbix image library. The ``_ensure_*`` calls below may upload
        # missing waypoint / role icons via ``image.create``; refresh the
        # index after to surface those fresh imageids — otherwise the very
        # first ``render()`` after a stale-state cleanup would resolve every
        # newly-uploaded icon to ``_ICON_FALLBACK_IMAGEID`` (the stock
        # Server icon) and the rendered map would show visible Server icons
        # where invisible waypoints belong.
        ensured_any = not self._waypoint_image_ensured or not self._role_icons_ensured
        self._ensure_waypoint_image()
        self._ensure_role_icons()
        if ensured_any:
            self._image_index = self._prefetch_images()
        if not plan.descriptor.name.startswith(self._name_prefix):
            raise RenderError(
                f"Map name {plan.descriptor.name!r} must start with prefix "
                f"{self._name_prefix!r} (cleanup safety convention)"
            )

        elements, links, shapes = self._build_payload(plan)
        payload: dict[str, Any] = {
            "name": plan.descriptor.name,
            "width": plan.descriptor.dimensions.width,
            "height": plan.descriptor.dimensions.height,
            "label_type": 0,
            "selements": elements,
            "links": links,
            "shapes": shapes,
            "description": self._marker,
        }
        sysmap_id = self._upsert(plan.descriptor.name, payload)
        logger.info("Rendered map %r (%s)", plan.descriptor.name, sysmap_id)
        return RenderedMap(target_id=sysmap_id, name=plan.descriptor.name, url=None)

    def _upsert(self, name: str, payload: dict[str, Any]) -> str:
        existing: list[dict[str, Any]] = self._zapi.map.get(
            filter={"name": name}, output=["sysmapid"]
        )
        if existing:
            sysmap_id = str(existing[0]["sysmapid"])
            try:
                self._zapi.map.update({"sysmapid": sysmap_id, **payload})
                return sysmap_id
            except (APIRequestError, ProcessingError) as exc:
                msg = str(exc).lower()
                if "not found" in msg or "no permissions" in msg:
                    # Map vanished between get and update — fall through to create.
                    pass
                else:
                    raise
        result = self._zapi.map.create(payload)
        return str(result["sysmapids"][0])

    # ------------------------------------------------------------------
    # Payload translation
    # ------------------------------------------------------------------

    def _build_payload(
        self, plan: RenderPlan
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        """Translate a RenderPlan into Zabbix sysmap selements/links/shapes.

        Containers (except the synthetic ``root``) become ``SHAPE_RECT``
        shapes. Hosts/gateways become ``SELEM_HOST`` selements with hostid
        linkage (so Zabbix shows status colors). Internet/localnet/reference
        nodes become ``SELEM_IMAGE`` selements (or ``SELEM_HOST`` for
        references that carry a host). Links are emitted only when both
        endpoints have selementids.
        """
        scale = plan.layout.scale
        root = plan.layout.tree.root
        ox = root.geometry.x if root.geometry is not None else 0
        oy = root.geometry.y if root.geometry is not None else 0
        icon_size = plan.layout.icon_size

        selements: list[dict[str, Any]] = []
        shapes: list[dict[str, Any]] = []
        node_to_selementid: dict[str, str] = {}
        next_id = 0

        for node in self._walk(root):
            if node.id == root.id:
                continue
            geom = node.geometry
            if geom is None:
                continue

            visual = plan.element_visuals.get(node.id)

            if node.node_type == NodeType.CONTAINER:
                shapes.append(self._container_shape(node, geom, visual, ox, oy, scale))
                continue

            if visual is None:
                raise RenderError(f"RenderPolicy did not populate visual for leaf {node.id!r}")

            next_id += 1
            selementid = str(next_id)
            node_to_selementid[node.id] = selementid
            selements.append(
                self._leaf_selement(
                    selementid=selementid,
                    node=node,
                    geom=geom,
                    visual=visual,
                    ox=ox,
                    oy=oy,
                    scale=scale,
                    icon_size=icon_size,
                )
            )

        links: list[dict[str, Any]] = []
        for (source_id, target_id), link_visual in plan.link_visuals.items():
            src = node_to_selementid.get(source_id)
            tgt = node_to_selementid.get(target_id)
            if src is None or tgt is None:
                continue
            links.append(self._link_payload(src, tgt, link_visual))

        return selements, links, shapes

    @staticmethod
    def _walk(node: HierarchyNode) -> Iterator[HierarchyNode]:
        yield node
        for child in node.children:
            yield from ZabbixSysmapRenderer._walk(child)

    @staticmethod
    def _scaled(val: int, origin: int, scale: float) -> int:
        return int((val - origin) * scale)

    @staticmethod
    def _scaled_dim(val: int, scale: float) -> int:
        return max(1, int(val * scale))

    def _container_shape(
        self,
        node: HierarchyNode,
        geom: Geometry,
        visual: ElementVisual | None,
        ox: int,
        oy: int,
        scale: float,
    ) -> dict[str, Any]:
        if visual is not None:
            text = visual.label_text
            background = visual.background_color or _DEFAULT_CONTAINER_BG
            border = visual.border_color or _DEFAULT_CONTAINER_BORDER
        else:
            text = node.label
            background = _DEFAULT_CONTAINER_BG
            border = _DEFAULT_CONTAINER_BORDER
        return {
            "type": SHAPE_RECT,
            "x": self._scaled(geom.x, ox, scale),
            "y": self._scaled(geom.y, oy, scale),
            "width": self._scaled_dim(geom.width, scale),
            "height": self._scaled_dim(geom.height, scale),
            "text": text,
            "text_valign": 1,  # 1 = top
            "text_halign": 0,  # 0 = center
            "border_type": 1,
            "background_color": background,
            "border_color": border,
            "font_size": 12,
            "zindex": 0,
        }

    def _leaf_selement(
        self,
        *,
        selementid: str,
        node: HierarchyNode,
        geom: Geometry,
        visual: ElementVisual,
        ox: int,
        oy: int,
        scale: float,
        icon_size: int,
    ) -> dict[str, Any]:
        elementtype = self._elementtype_for(node)

        def _iconid_for(override: str | None) -> str:
            return self._resolve_icon(override or visual.icon_id, icon_size)

        selement: dict[str, Any] = {
            "selementid": selementid,
            "elementtype": elementtype,
            "iconid_off": _iconid_for(visual.icon_off),
            "iconid_on": self._resolve_icon(visual.icon_id, icon_size),
            "iconid_disabled": _iconid_for(visual.icon_disabled),
            "iconid_maintenance": _iconid_for(visual.icon_maintenance),
            "x": self._scaled(geom.x, ox, scale),
            "y": self._scaled(geom.y, oy, scale),
            "label": self._element_label(visual),
            "label_location": visual.label_location,
            "elements": [],
        }
        if elementtype == SELEM_HOST:
            host = node.metadata.host
            if host is not None:
                selement["elements"] = [{"hostid": host.raw.host_id}]
        return selement

    @staticmethod
    def _elementtype_for(node: HierarchyNode) -> int:
        """Pick the Zabbix selement type for a leaf node.

        References resolve to ``SELEM_HOST`` when they carry a host (the
        common case — references propagate the original's metadata.host),
        otherwise fall back to ``SELEM_IMAGE``.
        """
        if node.node_type in (NodeType.HOST, NodeType.GATEWAY):
            return SELEM_HOST
        if node.node_type == NodeType.REFERENCE:
            return SELEM_HOST if node.metadata.host is not None else SELEM_IMAGE
        return SELEM_IMAGE

    @staticmethod
    def _link_payload(src: str, tgt: str, visual: LinkVisual) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "selementid1": src,
            "selementid2": tgt,
            "label": ZabbixSysmapRenderer._link_label(visual),
        }
        if visual.style == "dashed":
            payload["drawtype"] = 4
        return payload

    @staticmethod
    def _element_label(visual: ElementVisual) -> str:
        """Concatenate static label_text with macro-substituted metric_template.

        Mirrors :meth:`_link_label` for elements: if ``metric_template`` is set
        and both ``in_metric`` and ``out_metric`` are populated, substitute the
        ``${in}`` / ``${out}`` placeholders with Zabbix expression macros and
        append the result to ``label_text`` separated by a newline.
        """
        if not visual.metric_template or visual.in_metric is None or visual.out_metric is None:
            return visual.label_text
        in_macro = f"{{?last(/{visual.in_metric.technical_host}/{visual.in_metric.key})}}"
        out_macro = f"{{?last(/{visual.out_metric.technical_host}/{visual.out_metric.key})}}"
        metric_part = string.Template(visual.metric_template).safe_substitute(
            {"in": in_macro, "out": out_macro}
        )
        if not visual.label_text:
            return metric_part
        return f"{visual.label_text}\n{metric_part}"

    @staticmethod
    def _link_label(visual: LinkVisual) -> str:
        """Concatenate static label_text with macro-substituted metric_template.

        Mirror of :meth:`_element_label`: when ``metric_template`` is set and
        both refs are populated, substitute macros and concatenate with
        ``label_text`` separated by a newline. When refs are missing OR the
        template is empty, fall back to the static ``label_text`` alone.
        Symmetry between element and link renderers ensures a per-link
        ``label_override`` (e.g. server's VPN IP) is never silently dropped
        because the matched render rule also defines a ``metric_template``.
        """
        if not visual.metric_template or visual.in_metric is None or visual.out_metric is None:
            return visual.label_text
        in_macro = f"{{?last(/{visual.in_metric.technical_host}/{visual.in_metric.key})}}"
        out_macro = f"{{?last(/{visual.out_metric.technical_host}/{visual.out_metric.key})}}"
        metric_part = string.Template(visual.metric_template).safe_substitute(
            {"in": in_macro, "out": out_macro}
        )
        if not visual.label_text:
            return metric_part
        return f"{visual.label_text}\n{metric_part}"

    def _resolve_icon(self, icon_name: str, size: int) -> str:
        """Return imageid whose size is closest to ``size`` (ties prefer larger).

        Sized variants (those with a ``_(<n>)`` suffix) are always preferred
        over bare-name entries (indexed at size 0). Bare names are used only
        when no sized variant exists for the icon. If the icon is absent
        entirely a warning is logged and the last-resort fallback imageid is
        returned.
        """
        entries = self._image_index.get(icon_name)
        if not entries:
            logger.warning(
                "icon %r not found in Zabbix image library; using fallback imageid %s",
                icon_name,
                _ICON_FALLBACK_IMAGEID,
            )
            return _ICON_FALLBACK_IMAGEID
        sized = [(s, iid) for s, iid in entries if s > 0]
        candidates = sized if sized else entries
        chosen = min(candidates, key=lambda t: (abs(t[0] - size), -t[0]))
        return chosen[1]

    # ------------------------------------------------------------------
    # Cleanup + capabilities
    # ------------------------------------------------------------------

    def cleanup(self, marker: str) -> CleanupReport:
        """Delete every map carrying *both* the configured name prefix *and* the marker.

        The predicate is a strict AND: a map must satisfy ``name.startswith(prefix)``
        *and* contain ``marker`` in its description before it is eligible for
        deletion. Renaming a generated map (so it no longer carries the prefix)
        therefore opts the map out of automated cleanup, even if the description
        marker is still present — operator-renamed maps are preserved.
        """
        all_maps: list[dict[str, Any]] = self._zapi.map.get(
            output=["sysmapid", "name", "description"]
        )
        removed: list[str] = []
        skipped: list[str] = []
        errors: list[str] = []

        for m in all_maps:
            name = str(m.get("name", ""))
            description = str(m.get("description", ""))
            if not (name.startswith(self._name_prefix) and marker in description):
                continue
            try:
                self._zapi.map.delete(str(m["sysmapid"]))
                removed.append(name)
            except (APIRequestError, ProcessingError) as exc:
                errors.append(f"{name}: {exc}")
                skipped.append(name)

        return CleanupReport(removed_maps=removed, skipped_maps=skipped, errors=errors)

    def capabilities(self) -> RendererCapabilities:
        """Static feature manifest for Zabbix 7.x sysmaps (no nesting, 500-element cap)."""
        return RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
            font_char_px=6,
            label_below_icon_px=64,
            container_label_px=24,
        )
