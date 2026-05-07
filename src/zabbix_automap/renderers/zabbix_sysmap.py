"""Zabbix sysmap MapRenderer adapter.

Skeleton: idempotent upsert + safe cleanup + capability declaration.
The detailed payload-translation logic from the old renderer/zabbix_sysmap.py
is preserved in `_build_payload` and gets fully wired up in Phase 8 (Pipeline
integration) once RenderPolicy populates ElementVisual / LinkVisual.
"""

from __future__ import annotations

import logging
from typing import Any

from zabbix_utils import ZabbixAPI
from zabbix_utils.exceptions import APIRequestError, ProcessingError

from zabbix_automap.contracts import (
    CleanupReport,
    RenderedMap,
    RendererCapabilities,
    RenderPlan,
)

logger = logging.getLogger(__name__)


class RenderError(RuntimeError):
    """Raised when a RenderPlan cannot be applied to the target."""


class ZabbixSysmapRenderer:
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

    def render(self, plan: RenderPlan) -> RenderedMap:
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
            self._zapi.map.update({"sysmapid": sysmap_id, **payload})
            return sysmap_id
        result = self._zapi.map.create(payload)
        return str(result["sysmapids"][0])

    def _build_payload(
        self, _plan: RenderPlan
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        """Translate RenderPlan into Zabbix sysmap selements/links/shapes.

        Skeleton in Phase 2: returns empty payload (renders an empty named map).
        Phase 8 wires up the full translation from element_visuals / link_visuals.
        Parameter prefixed with underscore until then to satisfy static analysis.
        """
        return [], [], []

    def cleanup(self, marker: str) -> CleanupReport:
        all_maps: list[dict[str, Any]] = self._zapi.map.get(
            output=["sysmapid", "name", "description"]
        )
        removed: list[str] = []
        skipped: list[str] = []
        errors: list[str] = []

        for m in all_maps:
            name = str(m.get("name", ""))
            description = str(m.get("description", ""))
            if not (name.startswith(self._name_prefix) or marker in description):
                continue
            try:
                self._zapi.map.delete(str(m["sysmapid"]))
                removed.append(name)
            except (APIRequestError, ProcessingError) as exc:
                errors.append(f"{name}: {exc}")
                skipped.append(name)

        return CleanupReport(removed_maps=removed, skipped_maps=skipped, errors=errors)

    def capabilities(self) -> RendererCapabilities:
        return RendererCapabilities(
            supports_nested_maps=True,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
        )
