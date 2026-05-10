"""Render contracts. Plan from RenderPolicy → executor by MapRenderer."""

from __future__ import annotations

from dataclasses import dataclass, field

from zabbix_automap.contracts.layout import Geometry, LayoutResult
from zabbix_automap.contracts.topology import ItemRef


@dataclass(frozen=True)
class ElementVisual:
    """Backend-agnostic per-element rendering instructions.

    ``in_metric``/``out_metric``/``metric_template`` mirror the same fields
    on :class:`LinkVisual`. They are populated by ``RenderPolicy`` when a
    host node carries ``metadata.host_metrics`` so the renderer can show
    throughput inside the icon label without relying on a link line.
    """

    icon_id: str
    label_text: str
    background_color: str | None = None
    border_color: str | None = None
    icon_off: str | None = None
    icon_disabled: str | None = None
    icon_maintenance: str | None = None
    in_metric: ItemRef | None = None
    out_metric: ItemRef | None = None
    metric_template: str = ""
    label_location: int = -1  # -1=Zabbix auto; 0=bottom 1=left 2=right 3=top


@dataclass(frozen=True)
class LinkVisual:
    """Backend-agnostic link rendering instructions.

    ``label_text`` is the literal label rendered when ``metric_template`` is
    empty. ``metric_template`` is a ``string.Template`` string with
    ``${in}``/``${out}`` placeholders the renderer materialises with backend
    syntax (Zabbix ``{?last(...)}``, Prometheus ``rate(...)`` etc). When
    both are set, ``metric_template`` wins — the design assumes mutually
    exclusive use.
    """

    label_text: str
    style: str  # "solid" | "dashed"
    in_metric: ItemRef | None = None
    out_metric: ItemRef | None = None
    metric_template: str = ""


@dataclass(frozen=True)
class MapDescriptor:
    """Identity of a target map: name, canvas size, and the cleanup marker."""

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
    """Output of MapRenderer: identifier of a successfully rendered map."""

    target_id: str
    name: str
    url: str | None = None


@dataclass(frozen=True)
class RendererCapabilities:
    """Backend feature flags + tunable px metrics consumed by the layout/policy layers."""

    supports_nested_maps: bool
    supports_link_labels: bool
    supports_macros_in_labels: bool
    max_elements_per_map: int | None
    supports_dynamic_metrics: bool
    supports_explicit_layout: bool
    # Approximate px width per character in the renderer's default label font.
    # 6 ≈ Zabbix sysmap's actual rendered char width — earlier 5 underestimated
    # by ~20%, causing horizontal label overlap once 4-line metric labels
    # widened typical hostnames (vm-mos-00-00 + IP) past the 60 px estimate.
    font_char_px: int = 6
    # Px reserved below a HOST icon for its label text. 64 covers the new
    # 4-line host labels (name, IP, ↑Mbps, ↓Mbps) without crowding siblings.
    label_below_icon_px: int = 64
    # F-22: per-type dead zone below non-host leaf icons. Gateways carry
    # 2-line labels (name + IP), clouds typically have a single-line
    # label ("Internet" or subnet name), reference nodes match gateway
    # density. Smaller margin avoids unnecessary whitespace in the layout
    # while keeping enough breathing room for the actual rendered text.
    # Per-type lookup keyed by NodeType.value; defaults applied when a
    # type is missing. Mirrors ``label_below_icon_px`` semantically but
    # gives non-host leaves a more proportional padding.
    label_below_gateway_px: int = 40
    label_below_cloud_px: int = 24
    label_below_reference_px: int = 24
    # Header band height per container — Zabbix sysmap renders the container
    # title in a fixed band above the inner content. Folded into ``inner_h``
    # by the layout so the rectangle is tall enough to host the label without
    # overlapping children. Default raised from the original 20 → 24 in F-1
    # because Zabbix sysmap actually reserves ~24 px for the title band, and
    # 20 left children clipping into the label region on dense maps.
    container_label_px: int = 24
    # Extra horizontal padding reserved on each side of a host label inside
    # its grid cell (F-12). The leaf-cell width becomes
    # ``max(host_size, label_w + 2 * label_horizontal_margin_px)`` so adjacent
    # labels in the same row never share a hard edge. Necessary because
    # Zabbix renders glyphs slightly wider than ``len * font_char_px``
    # predicts (proportional font), and a 0-px theoretical gap can become a
    # real visual overlap (vm-mos-00-00 vs router-mos-00 in per-client maps).
    # Bumped 8 → 20 then back to 8 in F-14 calibration: 20 caused
    # visual_topology_lane fixture to regress from 2 → 46 crossings (23×
    # worse) because the wider cells starved lane_track's reserved
    # corridors. 8 keeps lane at 2 crossings; the residual ~13 px label
    # overlap on per-client maps is a fit_to_screen scaling artefact (cells
    # grow but scale compresses them at render time, net-zero) and needs a
    # different fix path — see F-15 candidate followup.
    label_horizontal_margin_px: int = 8
    # Number of trigger lines that can fire on a host's label simultaneously.
    # Each fired trigger adds a line to the rendered label height. Default 1
    # (single firing trigger) reserves 12 px above the base 64 px host band.
    # Tune up when hosts in the deployment routinely show multiple triggers.
    max_visible_trigger_rows: int = 1


@dataclass(frozen=True)
class CleanupReport:
    """Tally returned by ``MapRenderer.cleanup`` for marker-scoped map deletion."""

    removed_maps: list[str]
    skipped_maps: list[str]
    errors: list[str]
