"""Pipeline — main orchestrator wiring all layers.

Consumes :class:`AppConfig` and runs the full pipeline end-to-end::

    MonitoringSource -> EnrichmentPipeline -> ClientScope -> TopologyEngine
        -> AdaptiveLayoutAlgorithm -> RenderPolicy -> MapRenderer

Pipeline is the only entry point the CLI needs into the system. It supports
two construction modes:

- production: pass ``zapi=ZabbixAPI(...)`` and Pipeline builds the source +
  renderer from the registries using ``config.source.type`` and
  ``config.renderer.type``;
- tests: pass ``source=`` and ``renderer=`` directly (e.g.
  ``FakeMonitoringSource`` + ``CapturingMapRenderer``) for hermetic unit
  tests with no Docker dependency.
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from dataclasses import replace as dc_replace
from typing import Any, Literal

from pydantic import BaseModel
from zabbix_utils import ZabbixAPI
from zabbix_utils.exceptions import APIRequestError, ProcessingError

from zabbix_automap.client_scope import ClientScope
from zabbix_automap.config.app import AppConfig, TopologyRuleConfig
from zabbix_automap.config.enrichment import (
    DefaultValueSourceConfig,
    EnrichmentConfig,
    HostGroupSourceConfig,
    HostnamePatternSourceConfig,
    InventoryFieldSourceConfig,
    MacroSourceConfig,
    ResolverConfig,
    SubnetRuleSourceConfig,
    TagNamespaceSourceConfig,
    YamlOverrideSourceConfig,
)
from zabbix_automap.config.output import (
    LayoutSearchConfig,
    PerScopeLayoutSearch,
    VariantConfig,
)
from zabbix_automap.config.render_policy import RenderPolicyConfig
from zabbix_automap.contracts import EnrichedHost, ItemRef, RenderedMap, SearchResult
from zabbix_automap.contracts.enriched import ResolvedField
from zabbix_automap.contracts.render import RendererCapabilities
from zabbix_automap.contracts.scoring import CanvasTarget, ScoreWeights
from zabbix_automap.contracts.search import SearchBudget
from zabbix_automap.enrichment.pipeline import EnrichmentPipeline
from zabbix_automap.enrichment.resolver import FieldResolver
from zabbix_automap.enrichment.sources.base import MetadataSource
from zabbix_automap.enrichment.sources.default_value import (
    DefaultValueConfig,
    DefaultValueSource,
)
from zabbix_automap.enrichment.sources.host_group import (
    HostGroupConfig,
    HostGroupSource,
)
from zabbix_automap.enrichment.sources.hostname_pattern import (
    HostnamePatternConfig,
    HostnamePatternSource,
)
from zabbix_automap.enrichment.sources.inventory_field import (
    InventoryFieldConfig,
    InventoryFieldSource,
)
from zabbix_automap.enrichment.sources.macro import MacroConfig, MacroSource
from zabbix_automap.enrichment.sources.subnet_rule import (
    SubnetRuleConfig,
    SubnetRuleSource,
)
from zabbix_automap.enrichment.sources.tag_namespace import (
    TagNamespaceConfig,
    TagNamespaceSource,
)
from zabbix_automap.enrichment.sources.yaml_override import (
    YamlOverrideConfig,
    YamlOverrideSource,
)
from zabbix_automap.layout.scoring import GeometryScorer, GrowthReference
from zabbix_automap.layout.search.base import LayoutSearchStrategy, Scope
from zabbix_automap.layout.search.no_search import NoSearchStrategy
from zabbix_automap.layout.search.smart import SmartSearchStrategy
from zabbix_automap.layout.search.staged import StagedSearchStrategy
from zabbix_automap.render_policy.policy import RenderPolicy
from zabbix_automap.renderers import MapRenderer
from zabbix_automap.renderers.zabbix_sysmap import RenderError, ZabbixSysmapRenderer
from zabbix_automap.sources import MonitoringSource
from zabbix_automap.sources.base import HostQuery
from zabbix_automap.sources.host_traffic_items import resolve_host_traffic_item_keys
from zabbix_automap.sources.router_lan_items import resolve_router_lan_item_keys
from zabbix_automap.sources.vpn_traffic_items import resolve_vpn_traffic_item_keys
from zabbix_automap.sources.wan_items import resolve_wan_item_keys
from zabbix_automap.sources.zabbix import ZabbixMonitoringSource
from zabbix_automap.topology.declarative import DeclarativeRule, DeclarativeRuleSpec
from zabbix_automap.topology.engine import BuildReport, RuleEntry, TopologyEngine
from zabbix_automap.topology.rules import RULES

logger = logging.getLogger(__name__)


# Set of semantic field names handled directly by EnrichmentPipeline.
# Anything else in ``EnrichmentConfig.resolvers`` becomes an ``extras_resolver``.
_KNOWN_SEMANTIC_FIELDS: frozenset[str] = frozenset(
    {"location", "city", "role", "segment", "clients", "networks"}
)

# Roles whose hosts receive LAN-interface item prefetch (vm, server, hypervisor).
# Routers are excluded: they are handled by ``_prefetch_wan_items`` instead.
_HOST_TRAFFIC_ROLES: frozenset[str] = frozenset({"vm", "server", "hypervisor"})

# Exception types we treat as "expected, isolate per-map" failures during
# the per-client / admin / unscoped render loop. Backend transport errors
# and our own controlled RenderError are caught; ValueError/KeyError/etc
# propagate so programming bugs cannot hide behind a per-map "error" entry.
_RENDER_LOOP_EXCEPTIONS: tuple[type[BaseException], ...] = (
    APIRequestError,
    ProcessingError,
    OSError,
    RenderError,
)


LabelCompaction = Literal["full", "compact", "minimal"]

# Px reserved below an icon for label text, keyed by compaction level.
# ``full`` (64 px) covers 4-line host labels; ``compact`` (40 px) covers
# 2-line labels; ``minimal`` (20 px) is name-only.
_DEFAULT_LABEL_BAND: dict[str, int] = {"full": 64, "compact": 40, "minimal": 20}

# Discriminated dispatch table: each pydantic source config maps to a
# builder that wraps it in the runtime ``MetadataSource`` implementation.
# Defined at module level so adding a new source type is a single-line
# registration rather than a new branch in a long if-chain.
_METADATA_SOURCE_BUILDERS: dict[type, Callable[[Any], MetadataSource]] = {
    InventoryFieldSourceConfig: lambda cfg: InventoryFieldSource(
        InventoryFieldConfig(field=cfg.field, format=cfg.format)
    ),
    TagNamespaceSourceConfig: lambda cfg: TagNamespaceSource(TagNamespaceConfig(tag=cfg.tag)),
    MacroSourceConfig: lambda cfg: MacroSource(MacroConfig(macro=cfg.macro, format=cfg.format)),
    HostGroupSourceConfig: lambda cfg: HostGroupSource(HostGroupConfig(map=cfg.map)),
    SubnetRuleSourceConfig: lambda cfg: SubnetRuleSource(SubnetRuleConfig(rules=cfg.rules)),
    HostnamePatternSourceConfig: lambda cfg: HostnamePatternSource(
        HostnamePatternConfig(
            pattern=cfg.pattern,
            capture_group=cfg.capture_group,
            map=cfg.map,
        )
    ),
    # cfg.overrides is dict[str, str] in the schema; widen to dict[str, object]
    # to match YamlOverrideConfig (dict invariance).
    YamlOverrideSourceConfig: lambda cfg: YamlOverrideSource(
        YamlOverrideConfig(overrides=dict(cfg.overrides))
    ),
    DefaultValueSourceConfig: lambda cfg: DefaultValueSource(DefaultValueConfig(value=cfg.value)),
}


class _DeclarativeNoParams(BaseModel):
    """Empty params placeholder for declarative rules.

    ``DeclarativeRule.execute`` ignores its ``params`` argument (the rule is
    fully self-contained in its ``DeclarativeRuleSpec``), but ``RuleEntry``
    requires a ``BaseModel`` instance for protocol compliance. Pydantic v2
    disallows instantiating ``BaseModel`` directly, so we ship this empty
    subclass.
    """


@dataclass
class PipelineRunReport:
    """Result of one Pipeline.run() invocation.

    ``rendered`` lists every map successfully rendered.
    ``errors`` lists per-map failures (each scoped to a client/admin/unscoped
    section); any unexpected exception still propagates.
    ``search_history`` records ``(map_name, SearchResult)`` for every map
    successfully searched, exposing the iteration trace of the configured
    layout-search strategy.
    """

    rendered: list[RenderedMap]
    errors: list[str]
    search_history: list[tuple[str, SearchResult]] = field(default_factory=list)


def _typed_scope(s: str) -> Scope:
    """Narrow a runtime scope string to the ``Scope`` literal type."""
    if s == "client":
        return "client"
    if s == "admin":
        return "admin"
    if s == "unscoped":
        return "unscoped"
    raise ValueError(f"unknown scope: {s}")


def _compaction_for(scope: str) -> LabelCompaction:
    """Per-scope label compaction: clients get compact 2-line labels."""
    return "compact" if scope == "client" else "full"


class Pipeline:
    """Wires up the entire pipeline per AppConfig and runs end-to-end."""

    def __init__(
        self,
        config: AppConfig,
        *,
        zapi: ZabbixAPI | None = None,
        source: MonitoringSource | None = None,
        renderer: MapRenderer | None = None,
        use_routing_cache: bool = True,
    ) -> None:
        self._config = config
        self._zapi = zapi
        self._explicit_source = source
        self._explicit_renderer = renderer
        self._use_routing_cache = use_routing_cache

    # ── Construction helpers ─────────────────────────────────────────────

    def _build_source(self) -> MonitoringSource:
        if self._explicit_source is not None:
            return self._explicit_source
        if self._zapi is None:
            raise RuntimeError(
                "Pipeline requires a ZabbixAPI instance via zapi=... or an explicit source=..."
            )
        if self._config.source.type != "zabbix":
            raise ValueError(
                f"zapi-based construction supports only source.type='zabbix', "
                f"got {self._config.source.type!r}. Pass source=... explicitly "
                f"for non-Zabbix backends."
            )
        return ZabbixMonitoringSource(zapi=self._zapi)

    def _build_renderer(self) -> MapRenderer:
        if self._explicit_renderer is not None:
            return self._explicit_renderer
        if self._zapi is None:
            raise RuntimeError(
                "Pipeline requires a ZabbixAPI instance via zapi=... or an explicit renderer=..."
            )
        if self._config.renderer.type != "zabbix_sysmap":
            raise ValueError(
                f"zapi-based construction supports only "
                f"renderer.type='zabbix_sysmap', got "
                f"{self._config.renderer.type!r}. Pass renderer=... explicitly "
                f"for non-Zabbix backends."
            )
        return ZabbixSysmapRenderer(
            zapi=self._zapi,
            automap_name_prefix=self._config.renderer.automap_name_prefix,
            automap_description_marker=(self._config.renderer.automap_description_marker),
        )

    def _build_enrichment_pipeline(self) -> EnrichmentPipeline:
        cfg = self._config.enrichment
        location_resolver = self._maybe_resolver(cfg, "location")
        city_resolver = self._maybe_resolver(cfg, "city")
        role_resolver = self._maybe_resolver(cfg, "role")
        segment_resolver = self._maybe_resolver(cfg, "segment")
        networks_resolver = self._maybe_resolver(cfg, "networks")

        # ``clients`` is required (multi=True). If config omits it, supply
        # an empty multi-resolver so EnrichmentPipeline still constructs.
        clients_resolver = (
            self._make_resolver(cfg.resolvers["clients"])
            if "clients" in cfg.resolvers
            else FieldResolver(sources=[], multi=True)
        )

        peers_resolver = self._build_peers_resolver(cfg)

        extras_resolvers: dict[str, FieldResolver] = {
            field_name: self._make_resolver(resolver_cfg)
            for field_name, resolver_cfg in cfg.resolvers.items()
            if field_name not in _KNOWN_SEMANTIC_FIELDS
        }

        return EnrichmentPipeline(
            location_resolver=location_resolver,
            city_resolver=city_resolver,
            role_resolver=role_resolver,
            segment_resolver=segment_resolver,
            clients_resolver=clients_resolver,
            networks_resolver=networks_resolver,
            peers_resolver=peers_resolver,
            extras_resolvers=extras_resolvers,
        )

    @staticmethod
    def _build_peers_resolver(cfg: EnrichmentConfig) -> FieldResolver:
        sources: list[MetadataSource] = []
        for macro_name in cfg.peer_macros:
            sources.append(MacroSource(MacroConfig(macro=macro_name)))
        if cfg.peer_inventory_field:
            sources.append(
                InventoryFieldSource(
                    InventoryFieldConfig(field=cfg.peer_inventory_field, format="csv")
                )
            )
        return FieldResolver(sources=sources, multi=True)

    def _maybe_resolver(self, cfg: EnrichmentConfig, field: str) -> FieldResolver | None:
        if field not in cfg.resolvers:
            return None
        return self._make_resolver(cfg.resolvers[field])

    def _make_resolver(self, cfg: ResolverConfig) -> FieldResolver:
        return FieldResolver(
            sources=[self._make_metadata_source(s) for s in cfg.sources],
            multi=cfg.multi,
        )

    @staticmethod
    def _make_metadata_source(
        cfg: (
            InventoryFieldSourceConfig
            | TagNamespaceSourceConfig
            | MacroSourceConfig
            | HostGroupSourceConfig
            | SubnetRuleSourceConfig
            | HostnamePatternSourceConfig
            | YamlOverrideSourceConfig
            | DefaultValueSourceConfig
        ),
    ) -> MetadataSource:
        """Dispatch on the discriminated source-config type to its source class.

        Each branch builds the per-source dataclass config (which lives in
        the source module) from the matching pydantic schema config (which
        lives in :mod:`zabbix_automap.config.enrichment`).
        """
        builder = _METADATA_SOURCE_BUILDERS.get(type(cfg))
        if builder is None:
            raise ValueError(f"Unknown metadata source config: {type(cfg).__name__}")
        return builder(cfg)

    def _build_topology_engine(self) -> TopologyEngine:
        entries: list[RuleEntry] = []
        for rule_cfg in self._config.topology.rules:
            entries.append(self._make_rule_entry(rule_cfg))
        return TopologyEngine(rules=entries)

    @staticmethod
    def _make_rule_entry(rule_cfg: TopologyRuleConfig) -> RuleEntry:
        if rule_cfg.rule == "declarative":
            spec = DeclarativeRuleSpec.model_validate(rule_cfg.params)
            return RuleEntry(
                rule=DeclarativeRule(spec),
                params=_DeclarativeNoParams(),
                enabled=rule_cfg.enabled,
            )
        spec_entry = RULES.get(rule_cfg.rule)
        if spec_entry is None:
            raise ValueError(f"Unknown topology rule: {rule_cfg.rule}")
        params = spec_entry.params_cls.model_validate(rule_cfg.params)
        return RuleEntry(
            rule=spec_entry.rule_cls(),
            params=params,
            enabled=rule_cfg.enabled,
        )

    # ── Run ──────────────────────────────────────────────────────────────

    def _render_targets(
        self, enriched: list[EnrichedHost]
    ) -> Iterator[tuple[str, list[EnrichedHost], str, str, LayoutSearchConfig]]:
        """Yield ``(label, host_subset, map_name, scope, search_cfg)`` per output.

        Each scope (``client``/``admin``/``unscoped``) may emit one or more
        entries depending on per-scope variants configured in
        :class:`OutputConfig.per_scope_layout_search`. Multi-variant scopes
        produce one entry per variant, each with its own
        :class:`LayoutSearchConfig` that the pipeline runs through the
        corresponding :class:`LayoutSearchStrategy`.
        """
        prefix = self._config.renderer.automap_name_prefix
        if self._config.output.per_client_maps:
            for client in sorted(ClientScope.discover_clients(enriched)):
                for label_suffix, search_cfg in self._variants_for("client"):
                    yield (
                        f"client={client}{label_suffix}",
                        ClientScope.filter_for_client(enriched, client),
                        f"{prefix}{client}{label_suffix}",
                        "client",
                        search_cfg,
                    )
        if self._config.output.admin_overview:
            for label_suffix, search_cfg in self._variants_for("admin"):
                yield (
                    f"admin{label_suffix}",
                    enriched,
                    f"{prefix}admin-overview{label_suffix}",
                    "admin",
                    search_cfg,
                )
        if self._config.output.unscoped_map:
            for label_suffix, search_cfg in self._variants_for("unscoped"):
                yield (
                    f"unscoped{label_suffix}",
                    enriched,
                    f"{prefix}global{label_suffix}",
                    "unscoped",
                    search_cfg,
                )

    def _variants_for(self, scope: str) -> Iterator[tuple[str, LayoutSearchConfig]]:
        """Yield ``(name_suffix, resolved_search_config)`` per variant.

        A scope with no per-scope override yields a single entry using the
        global :class:`LayoutSearchConfig` defaults. A per-scope inline form
        yields a single entry with merged fields. A multi-variant form yields
        one entry per variant with the variant's name as the suffix.
        """
        base = self._config.output.layout_search
        per_scope = self._config.output.per_scope_layout_search.get(scope)
        if per_scope is None:
            yield "", base
            return
        if per_scope.variants:
            for variant in per_scope.variants:
                merged = self._merge_variant(base, variant)
                yield f"-{variant.name}", merged
        else:
            merged = self._merge_inline(base, per_scope)
            yield "", merged

    @staticmethod
    def _merge_inline(
        base: LayoutSearchConfig, per_scope: PerScopeLayoutSearch
    ) -> LayoutSearchConfig:
        """Single-variant override: per_scope inline fields override base.

        Uses ``is not None`` rather than ``or`` so explicit zero/empty values
        from the per-scope override are honoured rather than silently falling
        back to base. (Pydantic ``ge=1`` constraints in
        :class:`LayoutSearchConfig` reject 0/negative at config-load time —
        this is defence in depth.)
        """
        return LayoutSearchConfig.model_validate(
            {
                "strategy": (
                    per_scope.strategy if per_scope.strategy is not None else base.strategy
                ),
                "max_iterations": (
                    per_scope.max_iterations
                    if per_scope.max_iterations is not None
                    else base.max_iterations
                ),
                "plateau_iterations": (
                    per_scope.plateau_iterations
                    if per_scope.plateau_iterations is not None
                    else base.plateau_iterations
                ),
                "wall_clock_seconds": (
                    per_scope.wall_clock_seconds
                    if per_scope.wall_clock_seconds is not None
                    else base.wall_clock_seconds
                ),
                "canvas": (
                    per_scope.canvas if per_scope.canvas is not None else base.canvas
                ).model_dump(),
                "weights": (
                    per_scope.weights if per_scope.weights is not None else base.weights
                ).model_dump(),
            }
        )

    @staticmethod
    def _merge_variant(base: LayoutSearchConfig, variant: VariantConfig) -> LayoutSearchConfig:
        """Multi-variant: variant fields override base (per_scope inline ignored).

        Uses ``is not None`` rather than ``or`` so explicit zero/empty values
        from the variant override are honoured rather than silently falling
        back to base.
        """
        return LayoutSearchConfig.model_validate(
            {
                "strategy": (variant.strategy if variant.strategy is not None else base.strategy),
                "max_iterations": (
                    variant.max_iterations
                    if variant.max_iterations is not None
                    else base.max_iterations
                ),
                "plateau_iterations": (
                    variant.plateau_iterations
                    if variant.plateau_iterations is not None
                    else base.plateau_iterations
                ),
                "wall_clock_seconds": (
                    variant.wall_clock_seconds
                    if variant.wall_clock_seconds is not None
                    else base.wall_clock_seconds
                ),
                "canvas": variant.canvas.model_dump(),
                "weights": (
                    variant.weights if variant.weights is not None else base.weights
                ).model_dump(),
            }
        )

    def _search_for(
        self, scope: str, search_cfg: LayoutSearchConfig
    ) -> tuple[LayoutSearchStrategy, GeometryScorer, CanvasTarget, SearchBudget]:
        """Construct the (strategy, scorer, canvas, budget) bundle for one search.

        Builds the runtime objects the strategy needs from the per-variant
        :class:`LayoutSearchConfig`. ``scope`` selects the
        :class:`GeometryScorer` ``growth_reference`` (F-13): per-client
        maps run ``fit_to_screen`` so the canvas is a fixed viewport and
        ``canvas_growth`` is measured against the target canvas;
        admin/unscoped maps run ``fit_to_content`` so the canvas grows
        with the topology (5–14× the target on large fixtures is normal)
        and ``canvas_growth`` is measured against the first iteration's
        geometry instead.
        """
        canvas = CanvasTarget(
            width=search_cfg.canvas.width,
            height=search_cfg.canvas.height,
            aspect_tolerance=search_cfg.canvas.aspect_tolerance,
        )
        weights = ScoreWeights(
            crossings=search_cfg.weights.crossings,
            label_overlap=search_cfg.weights.label_overlap,
            aspect_penalty=search_cfg.weights.aspect_penalty,
            canvas_growth=search_cfg.weights.canvas_growth,
            canvas_growth_budget=search_cfg.weights.canvas_growth_budget,
            canvas_hard_cap=search_cfg.weights.canvas_hard_cap,
            edge_overlap=search_cfg.weights.edge_overlap,
            edge_overlap_angle_tol_deg=search_cfg.weights.edge_overlap_angle_tol_deg,
            edge_overlap_dist_tol_px=search_cfg.weights.edge_overlap_dist_tol_px,
            container_label_overlap=search_cfg.weights.container_label_overlap,
            container_border_cross=search_cfg.weights.container_border_cross,
        )
        growth_ref: GrowthReference = "target" if scope == "client" else "iteration_baseline"
        scorer = GeometryScorer(
            weights=weights,
            canvas=canvas,
            growth_reference=growth_ref,
        )
        budget = SearchBudget(
            max_iterations=search_cfg.max_iterations,
            plateau_iterations=search_cfg.plateau_iterations,
            wall_clock_seconds=search_cfg.wall_clock_seconds,
        )
        if search_cfg.strategy == "off":
            strategy: LayoutSearchStrategy = NoSearchStrategy(
                astar_host_threshold=self._config.output.astar_host_threshold,
                unscoped_routing=self._config.output.unscoped_routing,
                use_cache=self._use_routing_cache,
            )
        elif search_cfg.strategy == "staged":
            strategy = StagedSearchStrategy(use_cache=self._use_routing_cache)
        else:  # search_cfg.strategy == "smart"
            strategy = SmartSearchStrategy(use_cache=self._use_routing_cache)
        return strategy, scorer, canvas, budget

    def run(self) -> PipelineRunReport:
        """Fetch hosts, enrich, render every configured map.

        Returns a ``PipelineRunReport`` with one entry in ``rendered`` per
        successful map and one entry in ``errors`` per per-map failure
        (renderer raised an expected exception). Construction failures
        (unknown rule, missing API client) propagate.
        """
        source = self._build_source()
        renderer = self._build_renderer()
        enricher = self._build_enrichment_pipeline()
        engine = self._build_topology_engine()
        base_caps = renderer.capabilities()

        raw = source.fetch_hosts(HostQuery())
        enriched = enricher.enrich(raw)
        enriched = self._prefetch_wan_items(enriched, source)
        enriched = self._prefetch_router_lan_items(enriched, source)
        enriched = self._prefetch_host_traffic_items(enriched, source)
        enriched = self._prefetch_vpn_traffic_items(enriched, source)

        rendered: list[RenderedMap] = []
        errors: list[str] = []
        search_history: list[tuple[str, SearchResult]] = []

        # Cache TopologyEngine.build() results per host-subset identity so
        # multi-variant scopes (which share host_subset across variants) only
        # pay the build cost once. Keyed by ``id(host_subset)`` because each
        # render target carries the same list reference for every variant.
        build_cache: dict[int, BuildReport] = {}

        for label, host_subset, map_name, scope, search_cfg in self._render_targets(enriched):
            compaction = _compaction_for(scope)
            caps = dataclasses.replace(
                base_caps,
                label_below_icon_px=_DEFAULT_LABEL_BAND[compaction],
            )
            scoped_cfg = RenderPolicyConfig.model_validate(
                {**self._config.render_policy.model_dump(), "label_compaction": compaction}
            )
            policy = RenderPolicy(scoped_cfg, capabilities=caps)
            cache_key = id(host_subset)
            build_report = build_cache.get(cache_key)
            if build_report is None:
                build_report = engine.build(host_subset)
                build_cache[cache_key] = build_report
            self._safe_render(
                label=label,
                build_report=build_report,
                map_name=map_name,
                scope=scope,
                search_cfg=search_cfg,
                capabilities=caps,
                policy=policy,
                renderer=renderer,
                rendered=rendered,
                errors=errors,
                search_history=search_history,
            )

        return PipelineRunReport(
            rendered=rendered,
            errors=errors,
            search_history=search_history,
        )

    @staticmethod
    def _make_wan_resolved_field(
        in_item_id: str,
        out_item_id: str,
        technical_name: str,
        in_key: str,
        out_key: str,
        host_id: str,
    ) -> ResolvedField[object]:
        """Build a ``ResolvedField`` wrapping a ``(in_ref, out_ref)`` tuple."""
        wan_refs: tuple[ItemRef, ItemRef] = (
            ItemRef(item_id=in_item_id, technical_host=technical_name, key=in_key),
            ItemRef(item_id=out_item_id, technical_host=technical_name, key=out_key),
        )
        return ResolvedField[object](
            value=wan_refs,
            source="zabbix.fetch_items",
            confidence=1.0,
            detail=f"prefetch for router {host_id}",
        )

    @staticmethod
    def _prefetch_wan_items(
        enriched: list[EnrichedHost],
        source: MonitoringSource,
    ) -> list[EnrichedHost]:
        """Fetch WAN items for routers, returning a new list with extras populated.

        Failures (network/auth) leave ``extras['wan_items']`` unset so
        ``metric_stamping`` simply skips that link silently.
        """
        per_router_keys: dict[str, tuple[str, str]] = {}
        all_keys: set[str] = set()
        for h in enriched:
            if h.role is None or h.role.value != "router":
                continue
            in_key, out_key = resolve_wan_item_keys(h)
            per_router_keys[h.raw.host_id] = (in_key, out_key)
            all_keys.update({in_key, out_key})
        if not per_router_keys:
            return enriched

        try:
            items_by_host = source.fetch_items(
                host_ids=list(per_router_keys.keys()),
                key_prefixes=sorted(all_keys),
            )
        except (APIRequestError, ProcessingError, OSError) as exc:
            logger.warning("WAN item prefetch failed: %s", exc)
            return enriched

        new_enriched: list[EnrichedHost] = []
        for h in enriched:
            keys = per_router_keys.get(h.raw.host_id)
            if keys is None:
                new_enriched.append(h)
                continue
            in_key, out_key = keys
            host_items = items_by_host.get(h.raw.host_id, [])
            in_item = next((i for i in host_items if i.key == in_key), None)
            out_item = next((i for i in host_items if i.key == out_key), None)
            if in_item is None or out_item is None:
                new_enriched.append(h)
                continue
            wan_field = Pipeline._make_wan_resolved_field(
                in_item_id=in_item.item_id,
                out_item_id=out_item.item_id,
                technical_name=h.raw.technical_name,
                in_key=in_key,
                out_key=out_key,
                host_id=h.raw.host_id,
            )
            new_extras: dict[str, ResolvedField[object]] = dict(h.extras)
            new_extras["wan_items"] = wan_field
            new_enriched.append(dc_replace(h, extras=new_extras))
        return new_enriched

    @staticmethod
    def _prefetch_router_lan_items(
        enriched: list[EnrichedHost],
        source: MonitoringSource,
    ) -> list[EnrichedHost]:
        """Fetch LAN-side in/out items for routers, populate extras.

        Symmetric to ``_prefetch_wan_items``: WAN items (eth0 / wan_if) cover
        router→Internet:wan throughput; LAN items (eth1 / lan_if) cover
        router→localnet throughput so each link shows the bytes that actually
        ride it. Failures (auth, network) leave the extras unset and the
        downstream ``metric_stamping`` rule silently skips those routers.
        """
        per_router_keys: dict[str, tuple[str, str]] = {}
        all_keys: set[str] = set()
        for h in enriched:
            if h.role is None or h.role.value != "router":
                continue
            in_key, out_key = resolve_router_lan_item_keys(h)
            per_router_keys[h.raw.host_id] = (in_key, out_key)
            all_keys.update({in_key, out_key})
        if not per_router_keys:
            return enriched

        try:
            items_by_host = source.fetch_items(
                host_ids=list(per_router_keys.keys()),
                key_prefixes=sorted(all_keys),
            )
        except (APIRequestError, ProcessingError, OSError) as exc:
            logger.warning("router LAN item prefetch failed: %s", exc)
            return enriched

        new_enriched: list[EnrichedHost] = []
        for h in enriched:
            keys = per_router_keys.get(h.raw.host_id)
            if keys is None:
                new_enriched.append(h)
                continue
            in_key, out_key = keys
            host_items = items_by_host.get(h.raw.host_id, [])
            in_item = next((i for i in host_items if i.key == in_key), None)
            out_item = next((i for i in host_items if i.key == out_key), None)
            if in_item is None or out_item is None:
                new_enriched.append(h)
                continue
            in_ref = ItemRef(
                item_id=in_item.item_id,
                technical_host=h.raw.technical_name,
                key=in_key,
            )
            out_ref = ItemRef(
                item_id=out_item.item_id,
                technical_host=h.raw.technical_name,
                key=out_key,
            )
            rf: ResolvedField[object] = ResolvedField[object](
                value=(in_ref, out_ref),
                source="zabbix.fetch_items",
                confidence=1.0,
                detail=f"router lan prefetch for {h.raw.host_id}",
            )
            new_extras: dict[str, ResolvedField[object]] = dict(h.extras)
            new_extras["router_lan_items"] = rf
            new_enriched.append(dc_replace(h, extras=new_extras))
        return new_enriched

    @staticmethod
    def _prefetch_host_traffic_items(
        enriched: list[EnrichedHost],
        source: MonitoringSource,
    ) -> list[EnrichedHost]:
        """Fetch eth0 in/out items for non-router hosts, populate extras.

        Mirrors ``_prefetch_wan_items`` but targets vm/server/hypervisor roles
        (the producers of NODE-placement one-hop links). Failures (auth,
        network) leave the extras unset and downstream stamping silently skips
        those hosts — same pattern as ``wan_items``.
        """
        per_host_keys: dict[str, tuple[str, str]] = {}
        all_keys: set[str] = set()
        for h in enriched:
            if h.role is None or h.role.value not in _HOST_TRAFFIC_ROLES:
                continue
            in_key, out_key = resolve_host_traffic_item_keys(h)
            per_host_keys[h.raw.host_id] = (in_key, out_key)
            all_keys.update({in_key, out_key})
        if not per_host_keys:
            return enriched

        try:
            items_by_host = source.fetch_items(
                host_ids=list(per_host_keys.keys()),
                key_prefixes=sorted(all_keys),
            )
        except (APIRequestError, ProcessingError, OSError) as exc:
            logger.warning("host traffic item prefetch failed: %s", exc)
            return enriched

        new_enriched: list[EnrichedHost] = []
        for h in enriched:
            keys = per_host_keys.get(h.raw.host_id)
            if keys is None:
                new_enriched.append(h)
                continue
            in_key, out_key = keys
            host_items = items_by_host.get(h.raw.host_id, [])
            in_item = next((i for i in host_items if i.key == in_key), None)
            out_item = next((i for i in host_items if i.key == out_key), None)
            if in_item is None or out_item is None:
                new_enriched.append(h)
                continue
            in_ref = ItemRef(
                item_id=in_item.item_id,
                technical_host=h.raw.technical_name,
                key=in_key,
            )
            out_ref = ItemRef(
                item_id=out_item.item_id,
                technical_host=h.raw.technical_name,
                key=out_key,
            )
            rf: ResolvedField[object] = ResolvedField[object](
                value=(in_ref, out_ref),
                source="zabbix.fetch_items",
                confidence=1.0,
                detail=f"host traffic prefetch for {h.raw.host_id}",
            )
            new_extras: dict[str, ResolvedField[object]] = dict(h.extras)
            new_extras["host_traffic_items"] = rf
            new_enriched.append(dc_replace(h, extras=new_extras))
        return new_enriched

    @staticmethod
    def _prefetch_vpn_traffic_items(
        enriched: list[EnrichedHost],
        source: MonitoringSource,
    ) -> list[EnrichedHost]:
        """Fetch tun0 in/out items for VPN-tagged servers, populate extras.

        Mirrors ``_prefetch_host_traffic_items`` but targets only hosts
        carrying the ``automap.vpn_localnet`` tag (set by
        ``ServerGroupFactory`` when ``primitive.vpn_localnet`` is declared).
        Failures (auth, network) leave the extras unset and downstream
        stamping silently skips those hosts.
        """
        per_host_keys: dict[str, tuple[str, str]] = {}
        all_keys: set[str] = set()
        for h in enriched:
            if "automap.vpn_localnet" not in h.raw.tags:
                continue
            in_key, out_key = resolve_vpn_traffic_item_keys(h)
            per_host_keys[h.raw.host_id] = (in_key, out_key)
            all_keys.update({in_key, out_key})
        if not per_host_keys:
            return enriched

        try:
            items_by_host = source.fetch_items(
                host_ids=list(per_host_keys.keys()),
                key_prefixes=sorted(all_keys),
            )
        except (APIRequestError, ProcessingError, OSError) as exc:
            logger.warning("VPN traffic item prefetch failed: %s", exc)
            return enriched

        new_enriched: list[EnrichedHost] = []
        for h in enriched:
            keys = per_host_keys.get(h.raw.host_id)
            if keys is None:
                new_enriched.append(h)
                continue
            in_key, out_key = keys
            host_items = items_by_host.get(h.raw.host_id, [])
            in_item = next((i for i in host_items if i.key == in_key), None)
            out_item = next((i for i in host_items if i.key == out_key), None)
            if in_item is None or out_item is None:
                new_enriched.append(h)
                continue
            in_ref = ItemRef(
                item_id=in_item.item_id,
                technical_host=h.raw.technical_name,
                key=in_key,
            )
            out_ref = ItemRef(
                item_id=out_item.item_id,
                technical_host=h.raw.technical_name,
                key=out_key,
            )
            rf: ResolvedField[object] = ResolvedField[object](
                value=(in_ref, out_ref),
                source="zabbix.fetch_items",
                confidence=1.0,
                detail=f"vpn traffic prefetch for {h.raw.host_id}",
            )
            new_extras: dict[str, ResolvedField[object]] = dict(h.extras)
            new_extras["vpn_traffic_items"] = rf
            new_enriched.append(dc_replace(h, extras=new_extras))
        return new_enriched

    def _safe_render(
        self,
        *,
        label: str,
        build_report: BuildReport,
        map_name: str,
        scope: str,
        search_cfg: LayoutSearchConfig,
        capabilities: RendererCapabilities,
        policy: RenderPolicy,
        renderer: MapRenderer,
        rendered: list[RenderedMap],
        errors: list[str],
        search_history: list[tuple[str, SearchResult]],
    ) -> None:
        try:
            mapped, rule_errors, search_result = self._render_for_subset(
                build_report=build_report,
                scope=scope,
                search_cfg=search_cfg,
                capabilities=capabilities,
                policy=policy,
                renderer=renderer,
                map_name=map_name,
            )
        except _RENDER_LOOP_EXCEPTIONS as exc:
            errors.append(f"{label}: {exc}")
            logger.error("rendering %s failed: %s", label, exc, exc_info=True)
            return
        rendered.append(mapped)
        search_history.append((map_name, search_result))
        for err in rule_errors:
            errors.append(f"{label}: {err}")

    def _render_for_subset(
        self,
        *,
        build_report: BuildReport,
        scope: str,
        search_cfg: LayoutSearchConfig,
        capabilities: RendererCapabilities,
        policy: RenderPolicy,
        renderer: MapRenderer,
        map_name: str,
    ) -> tuple[RenderedMap, list[str], SearchResult]:
        strategy, scorer, canvas, budget = self._search_for(scope, search_cfg)
        typed_scope = _typed_scope(scope)
        search_result = strategy.search(
            build_report.tree,
            scope=typed_scope,
            capabilities=capabilities,
            canvas=canvas,
            scorer=scorer,
            budget=budget,
        )
        plan = policy.build_plan(search_result.winner.layout, map_name=map_name)
        rendered_map = renderer.render(plan)
        rule_errors = [f"rule {f.rule_name}: {f.message}" for f in build_report.rule_failures]
        return rendered_map, rule_errors, search_result
