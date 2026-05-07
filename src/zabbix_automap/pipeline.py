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

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel
from zabbix_utils import ZabbixAPI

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
from zabbix_automap.contracts import EnrichedHost, RenderedMap
from zabbix_automap.enrichment.peers import PeerResolver, PeerResolverConfig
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
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm
from zabbix_automap.render_policy.policy import RenderPolicy
from zabbix_automap.renderers import MapRenderer
from zabbix_automap.renderers.zabbix_sysmap import RenderError, ZabbixSysmapRenderer
from zabbix_automap.sources import MonitoringSource
from zabbix_automap.sources.base import HostQuery
from zabbix_automap.sources.zabbix import ZabbixMonitoringSource
from zabbix_automap.topology.engine import RuleEntry, TopologyEngine
from zabbix_automap.topology.rules import RULES
from zabbix_automap.topology.rules.hypervisor_subnet_subblocks import (
    HypervisorSubnetSubblocksParams,
)
from zabbix_automap.topology.rules.initial_placement import InitialPlacementParams
from zabbix_automap.topology.rules.internet_clouds import InternetCloudsParams
from zabbix_automap.topology.rules.internet_peer_links import InternetPeerLinksParams
from zabbix_automap.topology.rules.localnet_placement import LocalnetPlacementParams
from zabbix_automap.topology.rules.router_inner_placement import (
    RouterInnerPlacementParams,
)
from zabbix_automap.topology.rules.router_outer_connectivity import (
    RouterOuterConnectivityParams,
)
from zabbix_automap.topology.rules.router_subnet_references import (
    RouterSubnetReferencesParams,
)

logger = logging.getLogger(__name__)


# Registry mapping rule registry-keys to their pydantic Params classes.
# Adding a new rule requires touching one place: this map plus the rule's
# own module.
_PARAMS_FOR: dict[str, type[BaseModel]] = {
    "initial_placement": InitialPlacementParams,
    "hypervisor.subnet_subblocks": HypervisorSubnetSubblocksParams,
    "router.inner_placement": RouterInnerPlacementParams,
    "internet.clouds": InternetCloudsParams,
    "internet.peer_links": InternetPeerLinksParams,
    "router.outer_connectivity": RouterOuterConnectivityParams,
    "localnet.placement": LocalnetPlacementParams,
    "router.subnet_references": RouterSubnetReferencesParams,
}

# Set of semantic field names handled directly by EnrichmentPipeline.
# Anything else in ``EnrichmentConfig.resolvers`` becomes an ``extras_resolver``.
_KNOWN_SEMANTIC_FIELDS: frozenset[str] = frozenset(
    {"location", "city", "role", "segment", "clients", "networks"}
)

# Exception types we treat as "expected, isolate per-map" failures during
# the per-client / admin / unscoped render loop. Anything outside this tuple
# (e.g. AssertionError, TypeError from a programming bug) is allowed to
# propagate so it cannot be silently swallowed.
_RENDER_LOOP_EXCEPTIONS: tuple[type[BaseException], ...] = (
    ValueError,
    KeyError,
    RuntimeError,  # includes RenderError
    OSError,
    RenderError,
)


# Discriminated dispatch table: each pydantic source config maps to a
# builder that wraps it in the runtime ``MetadataSource`` implementation.
# Defined at module level so adding a new source type is a single-line
# registration rather than a new branch in a long if-chain.
_METADATA_SOURCE_BUILDERS: dict[type, Callable[[Any], MetadataSource]] = {
    InventoryFieldSourceConfig: lambda cfg: InventoryFieldSource(
        InventoryFieldConfig(field=cfg.field, format=cfg.format)
    ),
    TagNamespaceSourceConfig: lambda cfg: TagNamespaceSource(
        TagNamespaceConfig(tag=cfg.tag)
    ),
    MacroSourceConfig: lambda cfg: MacroSource(
        MacroConfig(macro=cfg.macro, format=cfg.format)
    ),
    HostGroupSourceConfig: lambda cfg: HostGroupSource(HostGroupConfig(map=cfg.map)),
    SubnetRuleSourceConfig: lambda cfg: SubnetRuleSource(
        SubnetRuleConfig(rules=cfg.rules)
    ),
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
    DefaultValueSourceConfig: lambda cfg: DefaultValueSource(
        DefaultValueConfig(value=cfg.value)
    ),
}


@dataclass
class PipelineRunReport:
    """Result of one Pipeline.run() invocation.

    ``rendered`` lists every map successfully rendered.
    ``errors`` lists per-map failures (each scoped to a client/admin/unscoped
    section); any unexpected exception still propagates.
    """

    rendered: list[RenderedMap]
    errors: list[str]


class Pipeline:
    """Wires up the entire pipeline per AppConfig and runs end-to-end."""

    def __init__(
        self,
        config: AppConfig,
        *,
        zapi: ZabbixAPI | None = None,
        source: MonitoringSource | None = None,
        renderer: MapRenderer | None = None,
    ) -> None:
        self._config = config
        self._zapi = zapi
        self._explicit_source = source
        self._explicit_renderer = renderer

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

        peer_resolver = PeerResolver(
            PeerResolverConfig(
                macro_patterns=list(cfg.peer_macros),
                inventory_field=cfg.peer_inventory_field,
            )
        )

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
            peer_resolver=peer_resolver,
            extras_resolvers=extras_resolvers,
        )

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
        rule_cls = RULES.get(rule_cfg.rule)
        if rule_cls is None:
            raise ValueError(f"Unknown topology rule: {rule_cfg.rule}")
        params_cls = _PARAMS_FOR.get(rule_cfg.rule)
        if params_cls is None:
            raise ValueError(f"No params class registered for rule: {rule_cfg.rule}")
        params = params_cls.model_validate(rule_cfg.params)
        return RuleEntry(rule=rule_cls(), params=params, enabled=rule_cfg.enabled)

    # ── Run ──────────────────────────────────────────────────────────────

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
        layout = AdaptiveLayoutAlgorithm()
        policy = RenderPolicy(self._config.render_policy, capabilities=renderer.capabilities())

        raw = source.fetch_hosts(HostQuery())
        enriched = enricher.enrich(raw)

        rendered: list[RenderedMap] = []
        errors: list[str] = []

        prefix = self._config.renderer.automap_name_prefix

        if self._config.output.per_client_maps:
            for client in sorted(ClientScope.discover_clients(enriched)):
                self._safe_render(
                    label=f"client={client}",
                    hosts=ClientScope.filter_for_client(enriched, client),
                    map_name=f"{prefix}{client}",
                    engine=engine,
                    layout=layout,
                    policy=policy,
                    renderer=renderer,
                    rendered=rendered,
                    errors=errors,
                )

        if self._config.output.admin_overview:
            self._safe_render(
                label="admin",
                hosts=enriched,
                map_name=f"{prefix}admin-overview",
                engine=engine,
                layout=layout,
                policy=policy,
                renderer=renderer,
                rendered=rendered,
                errors=errors,
            )

        if self._config.output.unscoped_map:
            self._safe_render(
                label="unscoped",
                hosts=enriched,
                map_name=f"{prefix}global",
                engine=engine,
                layout=layout,
                policy=policy,
                renderer=renderer,
                rendered=rendered,
                errors=errors,
            )

        return PipelineRunReport(rendered=rendered, errors=errors)

    def _safe_render(
        self,
        *,
        label: str,
        hosts: list[EnrichedHost],
        map_name: str,
        engine: TopologyEngine,
        layout: AdaptiveLayoutAlgorithm,
        policy: RenderPolicy,
        renderer: MapRenderer,
        rendered: list[RenderedMap],
        errors: list[str],
    ) -> None:
        try:
            rendered.append(
                self._render_for_subset(
                    hosts,
                    engine=engine,
                    layout=layout,
                    policy=policy,
                    renderer=renderer,
                    map_name=map_name,
                )
            )
        except _RENDER_LOOP_EXCEPTIONS as exc:
            errors.append(f"{label}: {exc}")
            logger.error("rendering %s failed: %s", label, exc, exc_info=True)

    @staticmethod
    def _render_for_subset(
        hosts: list[EnrichedHost],
        *,
        engine: TopologyEngine,
        layout: AdaptiveLayoutAlgorithm,
        policy: RenderPolicy,
        renderer: MapRenderer,
        map_name: str,
    ) -> RenderedMap:
        tree = engine.build(hosts)
        layout_result = layout.compute(tree, capabilities=renderer.capabilities())
        plan = policy.build_plan(layout_result, map_name=map_name)
        return renderer.render(plan)
