"""Render contracts. Plan from RenderPolicy → executor by MapRenderer."""

from __future__ import annotations

from dataclasses import dataclass, field

from zabbix_automap.contracts.layout import Geometry, LayoutResult


@dataclass(frozen=True)
class ElementVisual:
    icon_id: str
    label_text: str
    background_color: str | None = None
    border_color: str | None = None


@dataclass(frozen=True)
class LinkVisual:
    label_text: str
    style: str  # "solid" | "dashed"


@dataclass(frozen=True)
class MapDescriptor:
    name: str
    dimensions: Geometry
    automap_marker: str  # "[automap-managed]" — written to description for cleanup safety


@dataclass
class RenderPlan:
    """Pure-data declarative instructions for a single map."""

    descriptor: MapDescriptor
    layout: LayoutResult
    element_visuals: dict[str, ElementVisual] = field(default_factory=dict)
    link_visuals: dict[tuple[str, str], LinkVisual] = field(default_factory=dict)


@dataclass(frozen=True)
class RenderedMap:
    target_id: str
    name: str
    url: str | None = None


@dataclass(frozen=True)
class RendererCapabilities:
    supports_nested_maps: bool
    supports_link_labels: bool
    supports_macros_in_labels: bool
    max_elements_per_map: int | None
    supports_dynamic_metrics: bool
    supports_explicit_layout: bool


@dataclass(frozen=True)
class CleanupReport:
    removed_maps: list[str]
    skipped_maps: list[str]
    errors: list[str]
