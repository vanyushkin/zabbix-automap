"""Output + layout-search config models.

Hosts ``OutputConfig`` plus the layout-search schemas
(``CanvasConfig``, ``WeightsConfig``, ``LayoutSearchConfig``,
``VariantConfig``, ``PerScopeLayoutSearch``). These are split out from
``app.py`` so the layout-search subsystem has a focused module to grow
into without bloating the top-level config surface.

``OutputConfig`` is re-exported from ``zabbix_automap.config.app`` for
backward compatibility with existing call sites.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class CanvasConfig(BaseModel):
    """Canvas dimensions for a layout search target.

    ``aspect_tolerance`` is the relative slack allowed when measuring how
    closely a candidate layout matches the canvas aspect ratio (used by
    the aspect-penalty term in the search objective).
    """

    width: int = 1920
    height: int = 1080
    aspect_tolerance: float = 0.3

    @property
    def aspect_ratio(self) -> float:
        """Width / height ratio of the canvas target."""
        return self.width / self.height


class WeightsConfig(BaseModel):
    """Weights for the layout-search objective function.

    All terms feed into a single scalar score; tune relative magnitudes
    to bias the search toward fewer crossings, tighter labels, or a
    closer aspect-ratio match.

    **Defaults must match** :class:`zabbix_automap.contracts.scoring.ScoreWeights`
    field-by-field. Two parallel definitions (config dataclass vs runtime
    dataclass) mean a single drift produces a "the YAML default did
    nothing" footgun — F-24 caught exactly this on the F-16 ``edge_overlap``
    rebalance. ``Pipeline._build_search_args`` constructs ``ScoreWeights``
    from this config, so every field must round-trip.
    """

    crossings: float = 50.0
    host_label_overlap: float = 0.5  # WAS: label_overlap
    link_label_overlap: float = 20.0  # D2: NEW — link labels scored separately from host labels
    aspect_penalty: float = 220000.0  # Phase E.3: raised from 120000 (see ScoreWeights comment)
    canvas_growth: float = 1000.0
    canvas_growth_budget: float = 0.30
    canvas_hard_cap: float = 0.60
    edge_overlap: float = 156.0
    edge_overlap_angle_tol_deg: float = 5.0
    edge_overlap_dist_tol_px: float = 4.0
    container_label_overlap: float = 4.3
    container_border_cross: float = 294.0
    cluster_aspect_penalty: float = 990.0  # NEW: T6; raised Phase E
    icon_label_overlap: float = 1.0  # B2: per-pixel² cost of icon × label rect overlap
    parent_fill_penalty: float = 10.0  # C2: lowered Phase E (removes tall-stack reward)
    child_overflow_penalty: float = 100.0  # G2: px² cost of child exceeding parent bounds
    host_outside_container_penalty: float = 50_000.0  # G2: per-host cost of outside-container
    scale_floor_penalty: float = 2_000_000.0  # G5: catastrophic penalty when scale < 0.5


class LayoutSearchConfig(BaseModel):
    """Top-level layout-search defaults applied to every scope.

    Per-scope overrides in :class:`PerScopeLayoutSearch` can shadow any
    of these fields; unset overrides fall back to the values here.

    ``canvas_strategy`` (optional override, default ``None``) forces the
    canvas strategy regardless of scope-based defaults or ``is_variant``
    inference.  ``None`` means: defer to scope logic.  Set it to
    ``"fit_to_content"`` or ``"fit_to_screen"`` to pin the strategy for
    this scope / variant.  Plumbed through by M1.
    """

    strategy: Literal["staged", "smart", "off"] = "staged"
    # Default budget bumped from 16 → 24 and plateau from 3 → 6 (post sub-project 4
    # evaluation). With 4 routing strategies (gap_fill, lane_track, astar, hybrid)
    # × 6 perturbation axes, the v1 budget exited before Smart could explore the
    # routing dimension; on visual_topology test_client this missed an astar layout
    # at 12 crossings vs gap_fill's 17. The wider budget surfaces those wins. See
    # tests/integration/calibration/test_baseline_drift.py for the live regression
    # net.
    max_iterations: int = Field(default=24, ge=1)
    plateau_iterations: int = Field(default=6, ge=1)
    wall_clock_seconds: float | None = Field(default=None, gt=0)
    canvas: CanvasConfig = Field(default_factory=CanvasConfig)
    weights: WeightsConfig = Field(default_factory=WeightsConfig)
    canvas_strategy: Literal["fit_to_content", "fit_to_screen"] | None = None


class VariantConfig(BaseModel):
    """One named layout-search variant inside a multi-variant scope.

    Every variant carries its own canvas. Other fields are optional: an
    unset field falls back to the parent ``LayoutSearchConfig`` default.

    ``canvas_strategy`` (M1) pins the canvas strategy for this specific
    variant, overriding both the scope-based default and the ``is_variant``
    inference from H2.  ``None`` (default) means: inherit from scope logic
    (preserves existing behaviour for variants that do not set it).
    """

    name: str
    canvas: CanvasConfig
    strategy: Literal["staged", "smart", "off"] | None = None
    canvas_strategy: Literal["fit_to_content", "fit_to_screen"] | None = None
    max_iterations: int | None = Field(default=None, ge=1)
    plateau_iterations: int | None = Field(default=None, ge=1)
    wall_clock_seconds: float | None = Field(default=None, gt=0)
    weights: WeightsConfig | None = None


class PerScopeLayoutSearch(BaseModel):
    """Per-scope override block.

    Two mutually exclusive forms are supported:

    1. **Single-variant inline form** — set any of ``strategy`` /
       ``canvas`` / ``weights`` / ``max_iterations`` /
       ``plateau_iterations`` / ``wall_clock_seconds`` directly. Each set
       field overrides the matching field in
       :class:`LayoutSearchConfig`; unset fields fall through to the
       parent defaults.
    2. **Multi-variant form** — set ``variants: [...]`` to a list of
       :class:`VariantConfig`. The pipeline emits one map per variant.

    Mixing the two forms in a single scope is rejected at validation
    time; a config that does so is almost certainly a mistake.
    """

    strategy: Literal["staged", "smart", "off"] | None = None
    max_iterations: int | None = Field(default=None, ge=1)
    plateau_iterations: int | None = Field(default=None, ge=1)
    wall_clock_seconds: float | None = Field(default=None, gt=0)
    canvas: CanvasConfig | None = None
    weights: WeightsConfig | None = None
    variants: list[VariantConfig] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_form(self) -> PerScopeLayoutSearch:
        inline_fields = (
            "strategy",
            "canvas",
            "weights",
            "max_iterations",
            "plateau_iterations",
            "wall_clock_seconds",
        )
        has_inline = any(getattr(self, f) is not None for f in inline_fields)
        if has_inline and self.variants:
            raise ValueError(
                "per-scope layout-search: use either inline single-variant "
                "fields OR variants:[], not both",
            )
        return self


class OutputConfig(BaseModel):
    """Map-output preferences.

    Three independent toggles:
    - ``per_client_maps``: one map per discovered client (multi-tenant view).
    - ``admin_overview``: one combined map with every host.
    - ``unscoped_map``: a single global "all hosts" map (legacy parity).

    ``unscoped_routing`` selects the EdgeRouter strategy used for the
    unscoped map only (admin always uses ``lane_track``; per-client always
    uses ``gap_fill``).

    ``astar_host_threshold`` controls when admin/unscoped maps switch
    from ``lane_track`` to ``astar`` routing. When the post-enrichment
    leaf-host count exceeds this value, the pipeline picks ``astar`` for
    those scopes. Default 100; tune higher to keep using ``lane_track``
    on larger maps.

    ``layout_search`` carries the global layout-search defaults; each
    scope (per-client / admin / unscoped) can override any field via
    ``per_scope_layout_search``.
    """

    per_client_maps: bool = True
    admin_overview: bool = True
    unscoped_map: bool = False
    unscoped_routing: Literal["lane_track", "gap_fill"] = "lane_track"
    astar_host_threshold: int = Field(
        default=100,
        ge=0,
        description=(
            "Switch admin/unscoped maps from lane_track to astar routing "
            "when leaf host count exceeds this threshold."
        ),
    )
    layout_search: LayoutSearchConfig = Field(default_factory=LayoutSearchConfig)
    per_scope_layout_search: dict[str, PerScopeLayoutSearch] = Field(
        default_factory=dict,
    )
