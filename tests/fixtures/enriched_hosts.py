"""Builders for EnrichedHost. Covers ~90% of test setup needs."""

from __future__ import annotations

from tests.fixtures.monitoring import build_facts
from zabbix_automap.contracts import EnrichedHost, ResolvedField


def build_enriched(
    *,
    host_id: str = "1",
    technical_name: str = "host-test",
    inventory: dict[str, str] | None = None,
    tags: dict[str, list[str]] | None = None,
    macros: dict[str, str] | None = None,
    groups: list[str] | None = None,
    location: str | None = "Russia",
    city: str | None = "Moscow",
    role: str | None = "server",
    segment: str | None = None,
    clients: frozenset[str] = frozenset(),
    networks: list[str] | None = None,
    peers: list[str] | None = None,
    extras: dict[str, str] | None = None,
) -> EnrichedHost:
    """Build a fully-populated ``EnrichedHost`` for tests with sane defaults."""
    raw = build_facts(
        host_id=host_id,
        technical_name=technical_name,
        inventory=inventory,
        tags=tags,
        macros=macros,
        groups=groups,
    )

    def rf_or_none(value: str | None, source: str) -> ResolvedField[str] | None:
        if value is None:
            return None
        return ResolvedField(value=value, source=source, confidence=1.0)

    return EnrichedHost(
        raw=raw,
        location=rf_or_none(location, "test"),
        city=rf_or_none(city, "test"),
        role=rf_or_none(role, "test"),
        segment=rf_or_none(segment, "test"),
        clients=ResolvedField(value=clients, source="test", confidence=1.0),
        networks=ResolvedField(value=networks or [], source="test", confidence=1.0),
        peers=ResolvedField(value=frozenset(peers or []), source="test", confidence=1.0),
        extras={
            k: ResolvedField(value=v, source="test", confidence=1.0)
            for k, v in (extras or {}).items()
        },
    )
