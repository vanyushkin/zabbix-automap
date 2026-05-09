"""Shared helpers for ``test_pipeline*`` modules.

Construction helpers for AppConfig + RawHostFacts kept here so the pipeline
tests can be split across multiple files without duplication. Not a test
module — pytest skips files starting with ``_``.
"""

from __future__ import annotations

from tests.fixtures.monitoring import build_facts
from zabbix_automap.config.app import (
    AppConfig,
    OutputConfig,
    RendererConfig,
    RulesConfig,
    SourceConfig,
    TopologyRuleConfig,
    ZabbixSourceConfig,
)
from zabbix_automap.config.enrichment import EnrichmentConfig
from zabbix_automap.contracts import RawHostFacts


def all_rules_config() -> RulesConfig:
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


def enrichment_config_via_inventory() -> EnrichmentConfig:
    """Resolve location/city/role/segment/clients/networks from inventory fields."""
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


def build_app_config(
    *,
    output: OutputConfig | None = None,
    rules: RulesConfig | None = None,
    enrichment: EnrichmentConfig | None = None,
) -> AppConfig:
    return AppConfig(
        source=SourceConfig(
            type="zabbix",
            zabbix=ZabbixSourceConfig(url="http://fake/api"),
        ),
        renderer=RendererConfig(type="zabbix_sysmap"),
        enrichment=enrichment or enrichment_config_via_inventory(),
        topology=rules or all_rules_config(),
        output=output or OutputConfig(),
    )


def server(host_id: str, *, city: str, clients: str = "") -> RawHostFacts:
    inv = {
        "site_country": "Russia",
        "site_city": city,
        "site_rack": "server",
    }
    if clients:
        inv["clients"] = clients
    return build_facts(host_id=host_id, technical_name=f"srv-{host_id}", inventory=inv)
