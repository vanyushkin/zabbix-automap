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
    peers: ResolvedField[frozenset[str]]
    extras: dict[str, ResolvedField[object]] = field(default_factory=dict)


_TRUE_STRINGS: frozenset[str] = frozenset({"true", "yes", "1", "on"})
_FALSE_STRINGS: frozenset[str] = frozenset({"false", "no", "0", "off"})


@dataclass(frozen=True)
class ResolvedExtras:
    """Type-narrowed access to ``EnrichedHost.extras``.

    ``extras`` stays ``dict[str, ResolvedField[object]]`` for plugin freedom;
    consumers that want type safety go through this view's ``as_str``,
    ``as_int``, ``as_bool`` converters. Each converter returns ``None`` if
    the key is absent or the value cannot be coerced.

    NO suppressions: ``as_int`` uses explicit ``isinstance`` branches to
    narrow ``rf.value: object`` to ``int`` or ``str`` before any conversion;
    no ``# type: ignore`` is needed.
    """

    raw: dict[str, ResolvedField[object]]

    def as_str(self, key: str) -> str | None:
        """Return the extra at ``key`` as ``str``, or ``None`` if absent / not a string."""
        rf = self.raw.get(key)
        if rf is None or not isinstance(rf.value, str):
            return None
        return rf.value

    def as_int(self, key: str) -> int | None:
        """Return the extra at ``key`` as ``int``, coercing numeric strings; ``None`` on failure."""
        rf = self.raw.get(key)
        if rf is None:
            return None
        value = rf.value
        if isinstance(value, int):
            return value
        if isinstance(value, str):
            try:
                return int(value)
            except ValueError:
                return None
        return None

    def as_bool(self, key: str) -> bool | None:
        """Return the extra at ``key`` as ``bool`` (true/yes/1/on vs false/no/0/off) or ``None``."""
        rf = self.raw.get(key)
        if rf is None or not isinstance(rf.value, str):
            return None
        normalised = rf.value.lower()
        if normalised in _TRUE_STRINGS:
            return True
        if normalised in _FALSE_STRINGS:
            return False
        return None
