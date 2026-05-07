"""Pydantic schema for TopologySpec — declarative topology config.

The topology spec describes:
- A list of clients (each with their own cities + blocks)
- A list of shared cities (infra not assigned to a single client)

This is consumed by:
- TopologyGenerator (Task 5.6) — walks the spec and dispatches to PrimitiveFactories
- TopologyEngine (optionally) — uses spec to scope rules in declarative mode
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from zabbix_automap.contracts import TopologyPrimitiveUnion


class CitySpec(BaseModel):
    """A city container holding one or more topology primitives."""

    location: str
    city: str
    blocks: list[TopologyPrimitiveUnion] = Field(default_factory=list)


class ClientSpec(BaseModel):
    """A client (tenant) with their assigned cities."""

    name: str
    cities: list[CitySpec] = Field(default_factory=list)


class TopologySpec(BaseModel):
    """Top-level declarative description of an infrastructure.

    Generator: this drives host creation in monitoring.
    Builder (optional): this can scope rules to declared primitive instances.
    """

    clients: list[ClientSpec] = Field(default_factory=list)
    shared: list[CitySpec] = Field(default_factory=list)
