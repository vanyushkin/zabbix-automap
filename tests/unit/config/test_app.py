"""Tests for AppConfig — the top-level pydantic schema for the application."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from zabbix_automap.config.app import (
    AppConfig,
    OutputConfig,
    RendererConfig,
    RulesConfig,
    SourceConfig,
    TopologyRuleConfig,
)
from zabbix_automap.config.enrichment import EnrichmentConfig
from zabbix_automap.config.render_policy import RenderPolicyConfig


def test_minimal_app_config() -> None:
    """The smallest valid AppConfig: just source + renderer."""
    cfg = AppConfig.model_validate(
        {
            "source": {
                "type": "zabbix",
                "zabbix": {"url": "http://zbx.example/api_jsonrpc.php"},
            },
            "renderer": {"type": "zabbix_sysmap"},
        }
    )
    assert cfg.source.type == "zabbix"
    assert cfg.source.zabbix is not None
    assert cfg.source.zabbix.url == "http://zbx.example/api_jsonrpc.php"
    assert cfg.renderer.type == "zabbix_sysmap"
    # Defaults compose:
    assert isinstance(cfg.enrichment, EnrichmentConfig)
    assert isinstance(cfg.topology, RulesConfig)
    assert isinstance(cfg.render_policy, RenderPolicyConfig)
    assert isinstance(cfg.output, OutputConfig)
    assert cfg.topology_spec is None


def test_full_app_config_validates() -> None:
    """A fully-populated AppConfig validates cleanly."""
    cfg = AppConfig.model_validate(
        {
            "source": {
                "type": "zabbix",
                "zabbix": {
                    "url": "http://zbx/api",
                    "api_token": "tok-abc",
                },
            },
            "renderer": {
                "type": "zabbix_sysmap",
                "automap_name_prefix": "my-prefix-",
                "automap_description_marker": "[my-marker]",
            },
            "enrichment": {
                "resolvers": {
                    "city": {"sources": [{"type": "inventory_field", "field": "site_city"}]}
                }
            },
            "topology": {
                "rules": [
                    {"rule": "initial_placement", "params": {}, "enabled": True},
                ]
            },
            "render_policy": {"automap_marker": "[my-marker]"},
            "output": {
                "per_client_maps": False,
                "admin_overview": True,
                "unscoped_map": True,
            },
        }
    )
    assert cfg.source.zabbix is not None
    assert cfg.source.zabbix.api_token == "tok-abc"
    assert cfg.renderer.automap_name_prefix == "my-prefix-"
    assert len(cfg.topology.rules) == 1
    assert cfg.topology.rules[0].rule == "initial_placement"
    assert cfg.output.per_client_maps is False
    assert cfg.output.admin_overview is True
    assert cfg.output.unscoped_map is True


def test_missing_source_rejected() -> None:
    """AppConfig without `source` should fail validation."""
    with pytest.raises(ValidationError):
        AppConfig.model_validate({"renderer": {"type": "zabbix_sysmap"}})


def test_missing_renderer_rejected() -> None:
    """AppConfig without `renderer` should fail validation."""
    with pytest.raises(ValidationError):
        AppConfig.model_validate(
            {"source": {"type": "zabbix", "zabbix": {"url": "http://zbx/api"}}}
        )


def test_output_defaults() -> None:
    """OutputConfig defaults: per-client on, admin on, unscoped off."""
    cfg = OutputConfig()
    assert cfg.per_client_maps is True
    assert cfg.admin_overview is True
    assert cfg.unscoped_map is False


def test_output_config_default_astar_threshold() -> None:
    """astar_host_threshold defaults to 100."""
    cfg = OutputConfig()
    assert cfg.astar_host_threshold == 100


def test_output_config_custom_astar_threshold() -> None:
    """astar_host_threshold accepts a custom value."""
    cfg = OutputConfig(astar_host_threshold=250)
    assert cfg.astar_host_threshold == 250


def test_output_config_zero_threshold_allowed() -> None:
    """Zero is the boundary case: every map switches to astar."""
    cfg = OutputConfig(astar_host_threshold=0)
    assert cfg.astar_host_threshold == 0


def test_output_config_negative_threshold_rejected() -> None:
    """Negative threshold is invalid."""
    with pytest.raises(ValidationError):
        OutputConfig(astar_host_threshold=-1)


def test_topology_spec_is_optional() -> None:
    """topology_spec is optional — pipeline supports rule-only mode."""
    cfg = AppConfig.model_validate(
        {
            "source": {"type": "zabbix", "zabbix": {"url": "http://zbx/api"}},
            "renderer": {"type": "zabbix_sysmap"},
        }
    )
    assert cfg.topology_spec is None


def test_topology_rule_config_defaults() -> None:
    """TopologyRuleConfig: empty params + enabled by default."""
    cfg = TopologyRuleConfig.model_validate({"rule": "initial_placement"})
    assert cfg.rule == "initial_placement"
    assert cfg.params == {}
    assert cfg.enabled is True


def test_source_config_defaults() -> None:
    """SourceConfig defaults: type=zabbix, no credentials populated."""
    cfg = SourceConfig.model_validate({"zabbix": {"url": "http://zbx/api"}})
    assert cfg.type == "zabbix"
    assert cfg.zabbix is not None
    assert cfg.zabbix.api_token is None
    assert cfg.zabbix.user is None
    assert cfg.zabbix.password is None


def test_source_config_zabbix_block_required_when_type_zabbix() -> None:
    """source.type='zabbix' without source.zabbix block fails validation."""
    with pytest.raises(ValidationError):
        SourceConfig.model_validate({"type": "zabbix"})


def test_renderer_config_defaults() -> None:
    """RendererConfig defaults: zabbix_sysmap + standard prefix/marker."""
    cfg = RendererConfig()
    assert cfg.type == "zabbix_sysmap"
    assert cfg.automap_name_prefix == "automap-"
    assert cfg.automap_description_marker == "[automap-managed]"
