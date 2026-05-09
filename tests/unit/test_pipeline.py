"""Tests for Pipeline — end-to-end orchestrator wiring all layers.

Tests exercise the pipeline with FakeMonitoringSource + CapturingMapRenderer
so no Docker is required. The pipeline accepts pre-built source/renderer for
dependency injection.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Literal

import pytest
from zabbix_utils.exceptions import APIRequestError

from tests.fixtures.monitoring import build_facts
from zabbix_automap.config.app import (
    AppConfig,
    OutputConfig,
    RendererConfig,
    RulesConfig,
    SourceConfig,
    TopologyRuleConfig,
)
from zabbix_automap.config.enrichment import EnrichmentConfig
from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    RawHostFacts,
    RenderedMap,
    RenderPlan,
    ResolvedField,
)
from zabbix_automap.contracts.render import RendererCapabilities
from zabbix_automap.pipeline import Pipeline, PipelineRunReport
from zabbix_automap.renderers._testing import CapturingMapRenderer
from zabbix_automap.routing.astar import AStarRoutingStrategy
from zabbix_automap.routing.gap_fill import GapFillStrategy
from zabbix_automap.routing.lane_track import LaneTrackStrategy
from zabbix_automap.sources._testing import FakeMonitoringSource

# ── helpers ───────────────────────────────────────────────────────────────


def _all_rules_config() -> RulesConfig:
    """Return RulesConfig with every registered rule enabled at default params."""
    return RulesConfig(
        rules=[
            TopologyRuleConfig(rule="initial_placement"),
            TopologyRuleConfig(rule="hypervisor.subnet_subblocks"),
            TopologyRuleConfig(rule="router.inner_placement"),
            TopologyRuleConfig(rule="internet.clouds"),
            TopologyRuleConfig(rule="internet.peer_links"),
            TopologyRuleConfig(rule="router.outer_connectivity"),
            TopologyRuleConfig(rule="localnet.placement"),
            TopologyRuleConfig(rule="router.subnet_references"),
        ]
    )


def _enrichment_config_via_inventory() -> EnrichmentConfig:
    """Resolve location/city/role/segment/clients/networks from inventory fields.

    Hosts in tests carry inventory keys: ``site_country`` (location),
    ``site_city`` (city), ``site_rack`` (role), ``segment``, ``clients``
    (CSV multi), ``networks`` (CSV list).
    """
    return EnrichmentConfig.model_validate(
        {
            "resolvers": {
                "location": {
                    "sources": [{"type": "inventory_field", "field": "site_country"}],
                },
                "city": {
                    "sources": [{"type": "inventory_field", "field": "site_city"}],
                },
                "role": {
                    "sources": [{"type": "inventory_field", "field": "site_rack"}],
                },
                "segment": {
                    "sources": [{"type": "inventory_field", "field": "segment"}],
                },
                "clients": {
                    "sources": [{"type": "inventory_field", "field": "clients", "format": "csv"}],
                    "multi": True,
                },
                "networks": {
                    "sources": [{"type": "inventory_field", "field": "networks", "format": "csv"}],
                },
            },
        }
    )


def _build_app_config(
    *,
    output: OutputConfig | None = None,
    rules: RulesConfig | None = None,
    enrichment: EnrichmentConfig | None = None,
) -> AppConfig:
    from zabbix_automap.config.app import ZabbixSourceConfig

    return AppConfig(
        source=SourceConfig(
            type="zabbix",
            zabbix=ZabbixSourceConfig(url="http://fake/api"),
        ),
        renderer=RendererConfig(type="zabbix_sysmap"),
        enrichment=enrichment or _enrichment_config_via_inventory(),
        topology=rules or _all_rules_config(),
        output=output or OutputConfig(),
    )


def _server(host_id: str, *, city: str, clients: str = "") -> RawHostFacts:
    inv = {
        "site_country": "Russia",
        "site_city": city,
        "site_rack": "server",
    }
    if clients:
        inv["clients"] = clients
    return build_facts(host_id=host_id, technical_name=f"srv-{host_id}", inventory=inv)


# ── tests ─────────────────────────────────────────────────────────────────


class TestPipelineEmpty:
    def test_empty_hosts_yields_only_admin_map_by_default(self) -> None:
        """No hosts: per-client list is empty, but admin_overview still renders.

        OutputConfig defaults: per_client=True, admin=True, unscoped=False.
        With zero hosts, per-client loop has nothing to iterate, but admin
        still produces an overview map (just empty).
        """
        source = FakeMonitoringSource(hosts=[])
        renderer = CapturingMapRenderer()
        pipeline = Pipeline(_build_app_config(), source=source, renderer=renderer)
        report = pipeline.run()
        # Admin overview ran (no per-client clients to iterate, no unscoped).
        assert len(renderer.captured_plans) == 1
        assert report.errors == []
        assert isinstance(report, PipelineRunReport)

    def test_all_outputs_disabled_no_renders(self) -> None:
        """All output toggles off → no renders, no errors."""
        source = FakeMonitoringSource(hosts=[_server("1", city="Moscow")])
        renderer = CapturingMapRenderer()
        cfg = _build_app_config(
            output=OutputConfig(per_client_maps=False, admin_overview=False, unscoped_map=False)
        )
        pipeline = Pipeline(cfg, source=source, renderer=renderer)
        report = pipeline.run()
        assert renderer.captured_plans == []
        assert report.errors == []
        assert report.rendered == []


class TestPipelineRouting:
    def test_per_client_renders_one_map_per_client(self) -> None:
        """Two distinct clients → two per-client maps captured."""
        source = FakeMonitoringSource(
            hosts=[
                _server("1", city="Moscow", clients="acme"),
                _server("2", city="Berlin", clients="globex"),
            ]
        )
        renderer = CapturingMapRenderer()
        cfg = _build_app_config(
            output=OutputConfig(per_client_maps=True, admin_overview=False, unscoped_map=False)
        )
        pipeline = Pipeline(cfg, source=source, renderer=renderer)
        report = pipeline.run()
        assert len(renderer.captured_plans) == 2
        names = {p.descriptor.name for p in renderer.captured_plans}
        assert names == {"automap-acme", "automap-globex"}
        assert report.errors == []

    def test_admin_overview_renders_when_enabled(self) -> None:
        """admin_overview=True → one admin map captured."""
        source = FakeMonitoringSource(hosts=[_server("1", city="Moscow", clients="acme")])
        renderer = CapturingMapRenderer()
        cfg = _build_app_config(
            output=OutputConfig(per_client_maps=False, admin_overview=True, unscoped_map=False)
        )
        pipeline = Pipeline(cfg, source=source, renderer=renderer)
        pipeline.run()
        assert len(renderer.captured_plans) == 1
        assert renderer.captured_plans[0].descriptor.name == "automap-admin-overview"

    def test_unscoped_map_disabled_by_default(self) -> None:
        """OutputConfig() defaults unscoped_map=False → no global map."""
        source = FakeMonitoringSource(hosts=[_server("1", city="Moscow", clients="acme")])
        renderer = CapturingMapRenderer()
        cfg = _build_app_config()  # default OutputConfig
        pipeline = Pipeline(cfg, source=source, renderer=renderer)
        pipeline.run()
        names = {p.descriptor.name for p in renderer.captured_plans}
        assert "automap-global" not in names

    def test_unscoped_map_renders_when_enabled(self) -> None:
        """unscoped_map=True → single global map captured."""
        source = FakeMonitoringSource(hosts=[_server("1", city="Moscow", clients="acme")])
        renderer = CapturingMapRenderer()
        cfg = _build_app_config(
            output=OutputConfig(per_client_maps=False, admin_overview=False, unscoped_map=True)
        )
        pipeline = Pipeline(cfg, source=source, renderer=renderer)
        pipeline.run()
        assert len(renderer.captured_plans) == 1
        assert renderer.captured_plans[0].descriptor.name == "automap-global"

    def test_unclaimed_hosts_appear_only_in_admin_map(self) -> None:
        """Hosts with empty clients are skipped by per-client iteration."""
        source = FakeMonitoringSource(
            hosts=[
                _server("1", city="Moscow"),  # unclaimed
                _server("2", city="Berlin", clients="acme"),
            ]
        )
        renderer = CapturingMapRenderer()
        cfg = _build_app_config(
            output=OutputConfig(per_client_maps=True, admin_overview=False, unscoped_map=False)
        )
        pipeline = Pipeline(cfg, source=source, renderer=renderer)
        pipeline.run()
        # Only "acme" is a discovered client — host 1 is unclaimed.
        assert len(renderer.captured_plans) == 1
        assert renderer.captured_plans[0].descriptor.name == "automap-acme"


class TestPipelineRules:
    def test_rules_run_via_engine(self) -> None:
        """Verify topology rules executed: rendered tree has the host node."""
        source = FakeMonitoringSource(hosts=[_server("42", city="Moscow", clients="acme")])
        renderer = CapturingMapRenderer()
        cfg = _build_app_config()
        pipeline = Pipeline(cfg, source=source, renderer=renderer)
        pipeline.run()

        # Find the acme map plan.
        acme_plans = [p for p in renderer.captured_plans if p.descriptor.name == "automap-acme"]
        assert len(acme_plans) == 1
        plan = acme_plans[0]
        # The host element should be in element_visuals (initial_placement ran).
        assert "host:42" in plan.element_visuals

    def test_disabled_rule_skipped(self) -> None:
        """A rule with enabled=False is not run by the engine."""
        # Without initial_placement, no host nodes are created.
        rules = RulesConfig(
            rules=[
                TopologyRuleConfig(rule="initial_placement", enabled=False),
            ]
        )
        source = FakeMonitoringSource(hosts=[_server("1", city="Moscow", clients="acme")])
        renderer = CapturingMapRenderer()
        cfg = _build_app_config(rules=rules)
        pipeline = Pipeline(cfg, source=source, renderer=renderer)
        pipeline.run()
        # acme map has no host:1 element because initial_placement was skipped.
        acme_plans = [p for p in renderer.captured_plans if p.descriptor.name == "automap-acme"]
        assert len(acme_plans) == 1
        assert "host:1" not in acme_plans[0].element_visuals

    def test_unknown_rule_name_rejected(self) -> None:
        """Pipeline construction should fail loudly on bad rule name."""
        rules = RulesConfig(rules=[TopologyRuleConfig(rule="does.not.exist")])
        source = FakeMonitoringSource(hosts=[])
        renderer = CapturingMapRenderer()
        cfg = _build_app_config(rules=rules)
        pipeline = Pipeline(cfg, source=source, renderer=renderer)
        with pytest.raises(ValueError, match="Unknown topology rule"):
            pipeline.run()


class TestPipelineErrorHandling:
    def test_renderer_failure_collected_in_report(self) -> None:
        """An exception from one render call is collected, others continue."""

        class FlakyRenderer(CapturingMapRenderer):
            failed_once: bool = False

            def render(self, plan: RenderPlan) -> RenderedMap:
                # Fail on the first acme map; succeed otherwise.
                if not self.failed_once and plan.descriptor.name == "automap-acme":
                    self.failed_once = True
                    raise APIRequestError("simulated zabbix outage")
                return super().render(plan)

        source = FakeMonitoringSource(
            hosts=[
                _server("1", city="Moscow", clients="acme"),
                _server("2", city="Berlin", clients="globex"),
            ]
        )
        renderer = FlakyRenderer()
        cfg = _build_app_config(
            output=OutputConfig(per_client_maps=True, admin_overview=False, unscoped_map=False)
        )
        pipeline = Pipeline(cfg, source=source, renderer=renderer)
        report = pipeline.run()
        # Globex still rendered.
        names = {p.descriptor.name for p in renderer.captured_plans}
        assert "automap-globex" in names
        # acme failure collected.
        assert any("acme" in err for err in report.errors)


class TestPipelineNoApi:
    def test_pipeline_requires_zapi_or_explicit(self) -> None:
        """Without zapi or explicit source/renderer, building source raises."""
        cfg = _build_app_config()
        pipeline = Pipeline(cfg)  # no zapi, no source, no renderer
        with pytest.raises(RuntimeError, match="ZabbixAPI"):
            pipeline.run()


class TestPipelineProvenance:
    def test_rendered_list_matches_captured_plans(self) -> None:
        """PipelineRunReport.rendered length == number of successful renders."""
        source = FakeMonitoringSource(
            hosts=[
                _server("1", city="Moscow", clients="acme"),
                _server("2", city="Berlin", clients="globex"),
            ]
        )
        renderer = CapturingMapRenderer()
        cfg = _build_app_config(
            output=OutputConfig(per_client_maps=True, admin_overview=True, unscoped_map=True)
        )
        pipeline = Pipeline(cfg, source=source, renderer=renderer)
        report = pipeline.run()
        # 2 per-client + 1 admin + 1 unscoped = 4
        assert len(renderer.captured_plans) == 4
        assert len(report.rendered) == 4
        assert report.errors == []


class TestDeclarativeRuleWiring:
    def test_make_rule_entry_routes_declarative_to_declarative_rule(self) -> None:
        from pydantic import BaseModel

        from zabbix_automap.topology.declarative import DeclarativeRule

        cfg = TopologyRuleConfig(
            rule="declarative",
            params={
                "name": "ha_pair",
                "priority": 150,
                "match": {"role": "router"},
                "action": {
                    "group_by": "city",
                    "create_container": {"label_template": "HA: ${city}"},
                },
            },
            enabled=True,
        )
        entry = Pipeline._make_rule_entry(cfg)
        assert isinstance(entry.rule, DeclarativeRule)
        assert entry.rule.name == "ha_pair"
        assert entry.rule.priority == 150
        assert isinstance(entry.params, BaseModel)  # empty BaseModel placeholder

    def test_make_rule_entry_unknown_rule_still_raises(self) -> None:
        cfg = TopologyRuleConfig(rule="not.a.rule", params={}, enabled=True)
        with pytest.raises(ValueError, match="Unknown topology rule"):
            Pipeline._make_rule_entry(cfg)


# ── helpers for declarative end-to-end test ───────────────────────────────


def _walk_tree(node: HierarchyNode) -> Iterator[HierarchyNode]:
    """Yield ``node`` and every descendant in pre-order."""
    yield node
    for child in node.children:
        yield from _walk_tree(child)


def _router_host(
    *,
    host_id: str,
    technical_name: str,
    city: str,
    ha_pair_id: str,
    client: str = "acme",
) -> RawHostFacts:
    """Build a router RawHostFacts with the tags the declarative rule expects."""
    return build_facts(
        host_id=host_id,
        technical_name=technical_name,
        inventory={
            "site_country": "Russia",
            "site_city": city,
            "site_rack": "router",
            "clients": client,
        },
        tags={
            "ha_pair": ["true"],
            "ha_pair_id": [ha_pair_id],
        },
    )


class TestDeclarativeRuleEndToEnd:
    """End-to-end exercise of the declarative-rule wiring through Pipeline.

    Confirms the full path: AppConfig (with ``rule: declarative``) → Pipeline
    → TopologyEngine runs the declarative rule → resulting tree contains the
    container labelled per the rule's ``label_template``. Hermetic via
    ``FakeMonitoringSource`` + ``CapturingMapRenderer`` — no Docker.
    """

    def test_declarative_rule_groups_routers_by_ha_pair_id(self) -> None:
        rules = RulesConfig(
            rules=[
                TopologyRuleConfig(
                    rule="initial_placement",
                    params={"grouping_field_path": ["city"]},
                ),
                TopologyRuleConfig(
                    rule="declarative",
                    params={
                        "name": "ha_pair",
                        "priority": 150,
                        "match": {"role": "router", "tag": {"ha_pair": "true"}},
                        "action": {
                            "group_by": "tag.ha_pair_id",
                            "create_container": {
                                "label_template": "HA Pair: ${group_value}",
                            },
                        },
                    },
                ),
            ]
        )
        cfg = _build_app_config(
            output=OutputConfig(per_client_maps=False, admin_overview=False, unscoped_map=True),
            rules=rules,
        )

        source = FakeMonitoringSource(
            hosts=[
                _router_host(
                    host_id="r1",
                    technical_name="moscow-rtr-01",
                    city="Moscow",
                    ha_pair_id="alpha",
                ),
                _router_host(
                    host_id="r2",
                    technical_name="moscow-rtr-02",
                    city="Moscow",
                    ha_pair_id="alpha",
                ),
            ]
        )
        renderer = CapturingMapRenderer()
        pipeline = Pipeline(cfg, source=source, renderer=renderer)
        report = pipeline.run()

        assert report.errors == []
        assert len(renderer.captured_plans) == 1

        root = renderer.captured_plans[-1].layout.tree.root
        labels = {n.label for n in _walk_tree(root)}
        assert "HA Pair: alpha" in labels

        # And the routers are placed under the HA-pair container.
        ha_container = next(n for n in _walk_tree(root) if n.label == "HA Pair: alpha")
        child_ids = {c.id for c in ha_container.children}
        assert {"host:r1", "host:r2"} <= child_ids


def _enriched_host_with_clients(clients: set[str]) -> EnrichedHost:
    """Minimal EnrichedHost for _render_targets tests — only needs clients populated."""
    raw = RawHostFacts(
        source="test",
        host_id=str(hash(frozenset(clients))),
        technical_name=f"h-{'-'.join(sorted(clients))}",
        display_name=f"h-{'-'.join(sorted(clients))}",
    )
    return EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=None,
        segment=None,
        clients=ResolvedField(value=frozenset(clients), source="test", confidence=1.0),
        networks=ResolvedField(value=[], source="test", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="test", confidence=1.0),
    )


class TestRenderTargets:
    def test_render_targets_yields_per_client_admin_and_unscoped(self) -> None:
        cfg = AppConfig.model_validate(
            {
                "source": {"type": "zabbix", "zabbix": {"url": "http://fake/api"}},
                "renderer": {
                    "type": "zabbix_sysmap",
                    "automap_name_prefix": "automap-",
                },
                "output": {
                    "per_client_maps": True,
                    "admin_overview": True,
                    "unscoped_map": True,
                },
            }
        )
        pipeline = Pipeline(cfg)
        h1 = _enriched_host_with_clients({"acme"})
        h2 = _enriched_host_with_clients({"globex"})

        targets = list(pipeline._render_targets([h1, h2]))
        labels = [t[0] for t in targets]
        assert labels == [
            "client=acme",
            "client=globex",
            "admin",
            "unscoped",
        ]


class TestNarrowExceptions:
    def test_value_error_propagates(self) -> None:
        """A ValueError from a programming bug must NOT be swallowed."""
        cfg = AppConfig.model_validate(
            {
                "source": {"type": "zabbix", "zabbix": {"url": "http://fake/api"}},
                "renderer": {
                    "type": "zabbix_sysmap",
                    "automap_name_prefix": "automap-",
                },
                "output": {"unscoped_map": True},
            }
        )

        class _ValErrRenderer(CapturingMapRenderer):
            def render(self, plan: RenderPlan) -> RenderedMap:
                raise ValueError("oops")

        source = FakeMonitoringSource(hosts=[])
        pipeline = Pipeline(cfg, source=source, renderer=_ValErrRenderer())
        with pytest.raises(ValueError, match="oops"):
            pipeline.run()

    def test_apirequest_error_recorded_in_errors(self) -> None:
        cfg = AppConfig.model_validate(
            {
                "source": {"type": "zabbix", "zabbix": {"url": "http://fake/api"}},
                "renderer": {
                    "type": "zabbix_sysmap",
                    "automap_name_prefix": "automap-",
                },
                "output": {"unscoped_map": True},
            }
        )

        class _APIErrRenderer(CapturingMapRenderer):
            def render(self, plan: RenderPlan) -> RenderedMap:
                raise APIRequestError("zabbix down")

        source = FakeMonitoringSource(hosts=[])
        renderer = _APIErrRenderer()
        pipeline = Pipeline(cfg, source=source, renderer=renderer)
        report = pipeline.run()
        assert any("zabbix down" in err for err in report.errors)


def test_pipeline_prefetches_wan_items_for_routers() -> None:
    """Routers get extras['wan_items'] populated by Pipeline._prefetch_wan_items."""
    from zabbix_automap.contracts import HostItem, ItemRef

    captured: list[EnrichedHost] = []

    class _CapturingTreeRenderer(CapturingMapRenderer):
        def render(self, plan: RenderPlan) -> RenderedMap:
            for node in _walk_nodes(plan.layout.tree.root):
                host = node.metadata.host
                if host is not None:
                    captured.append(host)
            return super().render(plan)

    def _walk_nodes(node: HierarchyNode) -> Iterator[HierarchyNode]:
        yield node
        for child in node.children:
            yield from _walk_nodes(child)

    router_facts = build_facts(
        host_id="100",
        technical_name="rtr-msk-01",
        display_name="rtr-msk-01",
        inventory={
            "site_country": "EU",
            "site_city": "Moscow",
            "site_rack": "router",
            "clients": "demo",
            "networks": "10.0.0.0/24",
        },
        groups=["Templates/OS"],
        items=[
            HostItem(item_id="i1", key="net.if.in[eth0]", units="bps"),
            HostItem(item_id="i2", key="net.if.out[eth0]", units="bps"),
        ],
    )

    fake = FakeMonitoringSource(hosts=[router_facts])
    config = _build_app_config(output=OutputConfig(unscoped_map=True))
    Pipeline(config, source=fake, renderer=_CapturingTreeRenderer()).run()

    routers = [h for h in captured if h.role and h.role.value == "router"]
    assert routers, "router host not captured"
    rf = routers[0].extras.get("wan_items")
    assert rf is not None
    refs = rf.value
    assert isinstance(refs, tuple)
    assert len(refs) == 2
    in_ref, out_ref = refs
    assert isinstance(in_ref, ItemRef) and in_ref.key == "net.if.in[eth0]"
    assert isinstance(out_ref, ItemRef) and out_ref.key == "net.if.out[eth0]"


def test_prefetch_host_traffic_items_populates_extras_for_vms() -> None:
    """Pipeline prefetches eth0 in/out items for vm/server/hypervisor hosts
    and stores ``(in_ref, out_ref)`` in ``extras['host_traffic_items']``."""
    from tests.fixtures.monitoring import build_facts
    from zabbix_automap.contracts import EnrichedHost, HostItem, ResolvedField
    from zabbix_automap.pipeline import Pipeline
    from zabbix_automap.sources._testing import FakeMonitoringSource

    raw = build_facts(
        host_id="1",
        technical_name="vm-x",
        macros={"{$AUTOMAP_HOST_IF}": "eth0"},
        items=[
            HostItem(item_id="11", key="net.if.in[eth0]", units="bps"),
            HostItem(item_id="12", key="net.if.out[eth0]", units="bps"),
        ],
    )
    vm = EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value="vm", source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        networks=ResolvedField(value=[], source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
    )
    src = FakeMonitoringSource(hosts=[raw])

    out = Pipeline._prefetch_host_traffic_items([vm], src)

    assert "host_traffic_items" in out[0].extras
    pair = out[0].extras["host_traffic_items"].value
    assert isinstance(pair, tuple)
    in_ref, out_ref = pair
    assert in_ref.item_id == "11"
    assert in_ref.key == "net.if.in[eth0]"
    assert out_ref.item_id == "12"
    assert out_ref.key == "net.if.out[eth0]"


def test_prefetch_host_traffic_items_skips_routers() -> None:
    """Routers already get refs via ``_prefetch_wan_items`` — must not double-stamp."""
    from tests.fixtures.monitoring import build_facts
    from zabbix_automap.contracts import EnrichedHost, ResolvedField
    from zabbix_automap.pipeline import Pipeline
    from zabbix_automap.sources._testing import FakeMonitoringSource

    raw = build_facts(host_id="1", technical_name="r-x")
    router = EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value="router", source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        networks=ResolvedField(value=[], source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
    )
    src = FakeMonitoringSource(hosts=[raw])

    out = Pipeline._prefetch_host_traffic_items([router], src)

    assert "host_traffic_items" not in out[0].extras


def test_prefetch_vpn_traffic_items_populates_extras_for_vpn_servers() -> None:
    """Pipeline prefetches tun0 in/out items only for hosts with the
    automap.vpn_localnet tag, storing (in_ref, out_ref) in
    extras['vpn_traffic_items']."""
    from tests.fixtures.monitoring import build_facts
    from zabbix_automap.contracts import EnrichedHost, HostItem, ResolvedField
    from zabbix_automap.pipeline import Pipeline
    from zabbix_automap.sources._testing import FakeMonitoringSource

    raw = build_facts(
        host_id="1",
        technical_name="server-fra-00",
        macros={"{$AUTOMAP_VPN_IF}": "tun0"},
        tags={"automap.vpn_localnet": ["10.0.0.0/24"]},
        items=[
            HostItem(item_id="21", key="net.if.in[tun0]", units="bps"),
            HostItem(item_id="22", key="net.if.out[tun0]", units="bps"),
        ],
    )
    server = EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value="server", source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        networks=ResolvedField(value=[], source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
    )
    src = FakeMonitoringSource(hosts=[raw])

    out = Pipeline._prefetch_vpn_traffic_items([server], src)

    assert "vpn_traffic_items" in out[0].extras
    pair = out[0].extras["vpn_traffic_items"].value
    assert isinstance(pair, tuple)
    in_ref, out_ref = pair
    assert in_ref.item_id == "21"
    assert in_ref.key == "net.if.in[tun0]"
    assert out_ref.item_id == "22"


def test_prefetch_vpn_traffic_items_skips_non_vpn_hosts() -> None:
    """A vm without automap.vpn_localnet must not get vpn_traffic_items."""
    from tests.fixtures.monitoring import build_facts
    from zabbix_automap.contracts import EnrichedHost, ResolvedField
    from zabbix_automap.pipeline import Pipeline
    from zabbix_automap.sources._testing import FakeMonitoringSource

    raw = build_facts(host_id="2", technical_name="vm-x")
    vm = EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value="vm", source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        networks=ResolvedField(value=[], source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
    )
    src = FakeMonitoringSource(hosts=[raw])

    out = Pipeline._prefetch_vpn_traffic_items([vm], src)

    assert "vpn_traffic_items" not in out[0].extras


class TestLayoutAndRouterFor:
    """Strategy selection per map scope (admin / client / unscoped)."""

    @staticmethod
    def _minimal_app_config() -> AppConfig:
        return _build_app_config(
            output=OutputConfig(
                per_client_maps=True,
                admin_overview=True,
                unscoped_map=True,
            )
        )

    @staticmethod
    def _make_pipeline(
        *, unscoped_routing: Literal["lane_track", "gap_fill"] = "lane_track"
    ) -> Pipeline:
        cfg = _build_app_config(
            output=OutputConfig(
                per_client_maps=True,
                admin_overview=True,
                unscoped_map=True,
                unscoped_routing=unscoped_routing,
            )
        )
        return Pipeline(
            cfg,
            source=FakeMonitoringSource(hosts=[]),
            renderer=CapturingMapRenderer(),
        )

    @staticmethod
    def _base_caps() -> RendererCapabilities:
        return RendererCapabilities(
            supports_nested_maps=True,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=None,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
        )

    def test_admin_uses_lane_track_with_reserved_layout(self) -> None:
        from zabbix_automap.routing.lane_track import LaneTrackStrategy

        pipeline = self._make_pipeline()
        layout, router, _compaction, _caps = pipeline._layout_and_router_for(
            "admin", base_capabilities=self._base_caps()
        )
        assert isinstance(router, LaneTrackStrategy)
        assert layout._lane_strategy == "reserved"

    def test_per_client_uses_gap_fill_with_dense_layout(self) -> None:
        from zabbix_automap.routing.gap_fill import GapFillStrategy

        pipeline = self._make_pipeline()
        layout, router, _compaction, _caps = pipeline._layout_and_router_for(
            "client", base_capabilities=self._base_caps()
        )
        assert isinstance(router, GapFillStrategy)
        assert layout._lane_strategy == "dense"

    def test_unscoped_default_lane_track(self) -> None:
        from zabbix_automap.routing.lane_track import LaneTrackStrategy

        pipeline = self._make_pipeline(unscoped_routing="lane_track")
        layout, router, _compaction, _caps = pipeline._layout_and_router_for(
            "unscoped", base_capabilities=self._base_caps()
        )
        assert isinstance(router, LaneTrackStrategy)
        assert layout._lane_strategy == "reserved"

    def test_unscoped_overridden_to_gap_fill(self) -> None:
        from zabbix_automap.routing.gap_fill import GapFillStrategy

        pipeline = self._make_pipeline(unscoped_routing="gap_fill")
        layout, router, _compaction, _caps = pipeline._layout_and_router_for(
            "unscoped", base_capabilities=self._base_caps()
        )
        assert isinstance(router, GapFillStrategy)
        assert layout._lane_strategy == "reserved"

    def test_admin_returns_full_compaction_and_64px_label_band(self) -> None:
        from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm
        from zabbix_automap.routing.lane_track import LaneTrackStrategy

        pipeline = self._make_pipeline()
        layout, router, compaction, caps = pipeline._layout_and_router_for(
            "admin", base_capabilities=self._base_caps()
        )
        assert compaction == "full"
        assert caps.label_below_icon_px == 64
        assert isinstance(layout, AdaptiveLayoutAlgorithm)
        assert isinstance(router, LaneTrackStrategy)

    def test_client_returns_compact_compaction_and_40px_label_band(self) -> None:
        from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm
        from zabbix_automap.routing.gap_fill import GapFillStrategy

        pipeline = self._make_pipeline()
        layout, router, compaction, caps = pipeline._layout_and_router_for(
            "client", base_capabilities=self._base_caps()
        )
        assert compaction == "compact"
        assert caps.label_below_icon_px == 40
        assert isinstance(layout, AdaptiveLayoutAlgorithm)
        assert isinstance(router, GapFillStrategy)

    def test_unscoped_returns_full_compaction_and_64px_label_band(self) -> None:
        from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm
        from zabbix_automap.routing.lane_track import LaneTrackStrategy

        pipeline = self._make_pipeline()
        layout, router, compaction, caps = pipeline._layout_and_router_for(
            "unscoped", base_capabilities=self._base_caps()
        )
        assert compaction == "full"
        assert caps.label_below_icon_px == 64
        assert isinstance(layout, AdaptiveLayoutAlgorithm)
        assert isinstance(router, LaneTrackStrategy)

    def test_other_base_caps_fields_are_preserved(self) -> None:
        """dataclasses.replace must not clobber unrelated capabilities."""
        base = RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=False,
            supports_macros_in_labels=False,
            max_elements_per_map=250,
            supports_dynamic_metrics=False,
            supports_explicit_layout=False,
            font_char_px=8,
            container_label_px=30,
        )
        pipeline = self._make_pipeline()
        _layout, _router, _compaction, caps = pipeline._layout_and_router_for(
            "admin", base_capabilities=base
        )
        assert caps.font_char_px == 8
        assert caps.container_label_px == 30
        assert caps.max_elements_per_map == 250
        assert caps.supports_nested_maps is False

    def test_admin_uses_fit_to_content_canvas_strategy(self) -> None:
        from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm

        pipeline = self._make_pipeline()
        layout, _, _, _ = pipeline._layout_and_router_for(
            "admin", base_capabilities=self._base_caps()
        )
        assert isinstance(layout, AdaptiveLayoutAlgorithm)
        assert layout._canvas_strategy == "fit_to_content"

    def test_unscoped_uses_fit_to_content_canvas_strategy(self) -> None:
        pipeline = self._make_pipeline()
        layout, _, _, _ = pipeline._layout_and_router_for(
            "unscoped", base_capabilities=self._base_caps()
        )
        assert layout._canvas_strategy == "fit_to_content"

    def test_client_uses_fit_to_screen_canvas_strategy(self) -> None:
        pipeline = self._make_pipeline()
        layout, _, _, _ = pipeline._layout_and_router_for(
            "client", base_capabilities=self._base_caps()
        )
        assert layout._canvas_strategy == "fit_to_screen"

    def test_client_scope_yields_compact_element_rules(self) -> None:
        """Per-scope config should regenerate element_rules under compact mode.

        Regression test for the bug where model_copy(update=...) didn't fire
        the model_validator, leaving element_rules at full templates even when
        label_compaction was 'compact'.
        """
        from zabbix_automap.config.render_policy import RenderPolicyConfig
        from zabbix_automap.contracts import NodeType

        pipeline = self._make_pipeline()
        _layout, _router, compaction, _caps = pipeline._layout_and_router_for(
            "client", base_capabilities=self._base_caps()
        )
        assert compaction == "compact"

        cfg = pipeline._config
        scoped_cfg = RenderPolicyConfig.model_validate(
            {**cfg.render_policy.model_dump(), "label_compaction": compaction}
        )
        host_rule = next(r for r in scoped_cfg.element_rules if r.match_node_type == NodeType.HOST)
        # Compact host: single-line name, single-line metric (no newline)
        assert host_rule.visual.label_template == "${name}"
        assert "${ip}" not in host_rule.visual.label_template
        assert host_rule.visual.metric_template == "↑${in} ↓${out}"

    def test_admin_uses_lane_track_below_threshold(self) -> None:
        cfg = self._minimal_app_config()
        p = Pipeline(cfg)
        base_caps = self._base_caps()
        _, router, _, _ = p._layout_and_router_for(
            "admin",
            base_capabilities=base_caps,
            host_count=50,
        )
        # Default threshold is 100; 50 < 100 → lane_track
        assert isinstance(router, LaneTrackStrategy)

    def test_admin_uses_astar_above_threshold(self) -> None:
        cfg = self._minimal_app_config()
        p = Pipeline(cfg)
        base_caps = self._base_caps()
        _, router, _, _ = p._layout_and_router_for(
            "admin",
            base_capabilities=base_caps,
            host_count=150,
        )
        # 150 > 100 → astar
        assert isinstance(router, AStarRoutingStrategy)

    def test_unscoped_uses_astar_above_threshold(self) -> None:
        cfg = self._minimal_app_config()
        p = Pipeline(cfg)
        base_caps = self._base_caps()
        _, router, _, _ = p._layout_and_router_for(
            "unscoped",
            base_capabilities=base_caps,
            host_count=150,
        )
        assert isinstance(router, AStarRoutingStrategy)

    def test_unscoped_falls_back_to_unscoped_routing_below_threshold(self) -> None:
        """Below threshold, unscoped honors output.unscoped_routing (existing behavior)."""
        cfg = self._minimal_app_config()
        p = Pipeline(cfg)
        base_caps = self._base_caps()
        _, router, _, _ = p._layout_and_router_for(
            "unscoped",
            base_capabilities=base_caps,
            host_count=50,
        )
        # Default unscoped_routing is "lane_track"
        assert isinstance(router, LaneTrackStrategy)

    def test_per_client_always_gap_fill_regardless_of_count(self) -> None:
        cfg = self._minimal_app_config()
        p = Pipeline(cfg)
        base_caps = self._base_caps()
        _, router, _, _ = p._layout_and_router_for(
            "client",
            base_capabilities=base_caps,
            host_count=500,
        )
        assert isinstance(router, GapFillStrategy)

    def test_custom_astar_threshold_is_honored(self) -> None:
        """Threshold override on OutputConfig is consulted."""
        cfg = self._minimal_app_config().model_copy(
            update={"output": OutputConfig(astar_host_threshold=20)}
        )
        p = Pipeline(cfg)
        base_caps = self._base_caps()
        _, router, _, _ = p._layout_and_router_for(
            "admin",
            base_capabilities=base_caps,
            host_count=30,
        )
        # 30 > 20 → astar
        assert isinstance(router, AStarRoutingStrategy)
