from __future__ import annotations

import pytest
from pydantic import ValidationError

from zabbix_automap.config.enrichment import (
    EnrichmentConfig,
    InventoryFieldSourceConfig,
    ResolverConfig,
    TagNamespaceSourceConfig,
)


def test_minimal_enrichment_config() -> None:
    cfg = EnrichmentConfig()
    assert cfg.resolvers == {}
    assert cfg.peer_inventory_field is None
    assert "{$AUTOMAP_PEER}" in cfg.peer_macros


def test_resolver_with_sources() -> None:
    cfg = ResolverConfig.model_validate(
        {
            "sources": [
                {"type": "inventory_field", "field": "site_city"},
                {"type": "tag_namespace", "tag": "client"},
            ]
        }
    )
    assert len(cfg.sources) == 2
    assert isinstance(cfg.sources[0], InventoryFieldSourceConfig)
    assert isinstance(cfg.sources[1], TagNamespaceSourceConfig)


def test_invalid_source_type_rejected() -> None:
    with pytest.raises(ValidationError):
        ResolverConfig.model_validate({"sources": [{"type": "unknown_source"}]})


def test_full_enrichment_config_from_dict() -> None:
    cfg = EnrichmentConfig.model_validate(
        {
            "resolvers": {
                "city": {
                    "sources": [
                        {"type": "inventory_field", "field": "site_city"},
                        {"type": "default", "value": "Unknown"},
                    ]
                },
                "clients": {
                    "sources": [{"type": "tag_namespace", "tag": "client"}],
                    "multi": True,
                },
            }
        }
    )
    assert "city" in cfg.resolvers
    assert "clients" in cfg.resolvers
    assert cfg.resolvers["clients"].multi is True
