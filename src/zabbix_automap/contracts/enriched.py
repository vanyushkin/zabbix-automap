"""Enriched host model. Output of MetadataEnricher.

Each semantic field carries provenance: where it came from, with what confidence.
This is the foundation for future doctor/explain commands.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Generic, TypeVar

from zabbix_automap.contracts.facts import RawHostFacts

T = TypeVar("T")


@dataclass(frozen=True)
class ResolvedField(Generic[T]):
    """A semantic field resolved from one or more sources, with provenance."""

    value: T
    source: str
    confidence: float
    detail: str = ""


@dataclass(frozen=True)
class EnrichedHost:
    """Host with semantic fields resolved. THIS is what topology rules consume."""

    raw: RawHostFacts

    location: ResolvedField[str] | None
    city: ResolvedField[str] | None
    role: ResolvedField[str] | None
    segment: ResolvedField[str] | None
    clients: ResolvedField[frozenset[str]]
    networks: ResolvedField[list[str]]
    peers: list[ResolvedField[str]] = field(default_factory=list)
    extras: dict[str, ResolvedField[object]] = field(default_factory=dict)
