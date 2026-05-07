"""Pydantic config schemas for the enrichment pipeline.

Each metadata source has a discriminated config; ResolverConfig wires them
into FieldResolver instances; EnrichmentConfig is the root.

Pydantic validates configs at startup so config errors fail loud at boundary.
"""

from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field


class InventoryFieldSourceConfig(BaseModel):
    type: Literal["inventory_field"] = "inventory_field"
    field: str
    format: Literal["str", "csv"] = "str"


class TagNamespaceSourceConfig(BaseModel):
    type: Literal["tag_namespace"] = "tag_namespace"
    tag: str


class MacroSourceConfig(BaseModel):
    type: Literal["macro"] = "macro"
    macro: str
    format: Literal["str", "csv"] = "str"


class HostGroupSourceConfig(BaseModel):
    type: Literal["host_group"] = "host_group"
    map: dict[str, str]


class SubnetRuleSourceConfig(BaseModel):
    type: Literal["subnet_rule"] = "subnet_rule"
    rules: dict[str, str]


class HostnamePatternSourceConfig(BaseModel):
    type: Literal["hostname_pattern"] = "hostname_pattern"
    pattern: str
    capture_group: str
    map: dict[str, str] = Field(default_factory=dict)


class YamlOverrideSourceConfig(BaseModel):
    type: Literal["yaml_override"] = "yaml_override"
    overrides: dict[str, str] = Field(default_factory=dict)


class DefaultValueSourceConfig(BaseModel):
    type: Literal["default"] = "default"
    value: str


SourceConfigUnion = Annotated[
    Union[
        InventoryFieldSourceConfig,
        TagNamespaceSourceConfig,
        MacroSourceConfig,
        HostGroupSourceConfig,
        SubnetRuleSourceConfig,
        HostnamePatternSourceConfig,
        YamlOverrideSourceConfig,
        DefaultValueSourceConfig,
    ],
    Field(discriminator="type"),
]


class ResolverConfig(BaseModel):
    sources: list[SourceConfigUnion]
    multi: bool = False


class EnrichmentConfig(BaseModel):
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
