"""Pydantic config schemas for the enrichment pipeline.

Each metadata source has a discriminated config; ResolverConfig wires them
into FieldResolver instances; EnrichmentConfig is the root.

Pydantic validates configs at startup so config errors fail loud at boundary.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field


class InventoryFieldSourceConfig(BaseModel):
    """Schema for the ``inventory_field`` enrichment source."""

    type: Literal["inventory_field"] = "inventory_field"
    field: str
    format: Literal["str", "csv"] = "str"


class TagNamespaceSourceConfig(BaseModel):
    """Schema for the ``tag_namespace`` enrichment source."""

    type: Literal["tag_namespace"] = "tag_namespace"
    tag: str


class MacroSourceConfig(BaseModel):
    """Schema for the ``macro`` enrichment source."""

    type: Literal["macro"] = "macro"
    macro: str
    format: Literal["str", "csv"] = "str"


class HostGroupSourceConfig(BaseModel):
    """Schema for the ``host_group`` enrichment source."""

    type: Literal["host_group"] = "host_group"
    map: dict[str, str]


class SubnetRuleSourceConfig(BaseModel):
    """Schema for the ``subnet_rule`` enrichment source."""

    type: Literal["subnet_rule"] = "subnet_rule"
    rules: dict[str, str]


class HostnamePatternSourceConfig(BaseModel):
    """Schema for the ``hostname_pattern`` enrichment source."""

    type: Literal["hostname_pattern"] = "hostname_pattern"
    pattern: str
    capture_group: str
    map: dict[str, str] = Field(default_factory=dict)


class YamlOverrideSourceConfig(BaseModel):
    """Schema for the ``yaml_override`` enrichment source."""

    type: Literal["yaml_override"] = "yaml_override"
    overrides: dict[str, str] = Field(default_factory=dict)


class DefaultValueSourceConfig(BaseModel):
    """Schema for the ``default`` enrichment source (constant fallback)."""

    type: Literal["default"] = "default"
    value: str


SourceConfigUnion = Annotated[
    InventoryFieldSourceConfig
    | TagNamespaceSourceConfig
    | MacroSourceConfig
    | HostGroupSourceConfig
    | SubnetRuleSourceConfig
    | HostnamePatternSourceConfig
    | YamlOverrideSourceConfig
    | DefaultValueSourceConfig,
    Field(discriminator="type"),
]


class ResolverConfig(BaseModel):
    """Per-field resolver chain: ordered sources plus single-vs-multi mode."""

    sources: list[SourceConfigUnion]
    multi: bool = False


class EnrichmentConfig(BaseModel):
    """Root schema for the ``enrichment`` config block."""

    resolvers: dict[str, ResolverConfig] = Field(default_factory=dict)
    peer_macros: list[str] = Field(
        default_factory=lambda: [
            "{$AUTOMAP_PEER}",
            "{$AUTOMAP_PEER_2}",
            "{$AUTOMAP_PEER_3}",
            "{$AUTOMAP_PEER_4}",
            "{$AUTOMAP_PEER_5}",
        ]
    )
    peer_inventory_field: str | None = None
