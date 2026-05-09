"""Builders for RawHostFacts. Use in unit tests instead of mocking ZabbixAPI."""

from __future__ import annotations

from zabbix_automap.contracts import HostInterface, HostItem, RawHostFacts


def build_facts(
    *,
    host_id: str = "1",
    technical_name: str = "host-test",
    display_name: str | None = None,
    interfaces: list[HostInterface] | None = None,
    inventory: dict[str, str] | None = None,
    tags: dict[str, list[str]] | None = None,
    macros: dict[str, str] | None = None,
    groups: list[str] | None = None,
    items: list[HostItem] | None = None,
    source: str = "test",
) -> RawHostFacts:
    """Build a ``RawHostFacts`` with empty-list defaults for every collection field."""
    return RawHostFacts(
        source=source,
        host_id=host_id,
        technical_name=technical_name,
        display_name=display_name or technical_name,
        interfaces=interfaces or [HostInterface(name="agent", ip="10.0.0.1", is_main=True)],
        inventory=inventory or {},
        tags=tags or {},
        macros=macros or {},
        groups=groups or [],
        items=items or [],
    )
