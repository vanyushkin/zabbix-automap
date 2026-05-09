"""MonitoringSource protocol + supporting types."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable

from zabbix_automap.contracts import HostItem, RawHostFacts


@dataclass(frozen=True)
class HostQuery:
    """Filter spec for fetching hosts. Source-agnostic."""

    groups: list[str] | None = None
    tags: dict[str, list[str]] | None = None
    status: Literal["enabled", "all"] = "enabled"
    additional_filters: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class SourceHealth:
    """Result of ``MonitoringSource.health_check`` — availability, version, latency, error."""

    available: bool
    version: str
    latency_ms: float
    error: str | None = None


@runtime_checkable
class MonitoringSource(Protocol):
    """Adapter for fetching host data from a monitoring system."""

    name: str

    def fetch_hosts(self, query: HostQuery) -> list[RawHostFacts]:
        """Bulk-fetch hosts matching query in ONE API call."""

    def fetch_items(
        self, host_ids: list[str], key_prefixes: list[str]
    ) -> dict[str, list[HostItem]]:
        """Batched item lookup. Returns host_id → matching items."""

    def resolve_macro(self, host_id: str, macro_name: str) -> str | None:
        """Resolve effective macro value with template/global inheritance."""

    def health_check(self) -> SourceHealth:
        """Quick connectivity/auth check."""
