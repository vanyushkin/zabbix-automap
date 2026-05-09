"""In-memory MonitoringSource for unit tests. NO Docker required.

Used to test builder/topology/policy without a live Zabbix instance.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from zabbix_automap.contracts import HostItem, RawHostFacts
from zabbix_automap.sources.base import HostQuery, SourceHealth


@dataclass
class FakeMonitoringSource:
    """In-memory ``MonitoringSource`` test double.

    Used by unit tests to drive the pipeline without a live Zabbix instance.
    """

    name: str = "fake"
    hosts: list[RawHostFacts] = field(default_factory=list)

    def fetch_hosts(self, query: HostQuery) -> list[RawHostFacts]:
        """Return the seeded ``hosts`` filtered by ``query.groups`` and ``query.tags``."""
        result = list(self.hosts)

        if query.groups is not None:
            wanted = set(query.groups)
            result = [h for h in result if wanted & set(h.groups)]

        if query.tags is not None:
            for tag_key, tag_values in query.tags.items():
                wanted_values = set(tag_values)
                result = [h for h in result if wanted_values & set(h.tags.get(tag_key, []))]

        return result

    def fetch_items(
        self, host_ids: list[str], key_prefixes: list[str]
    ) -> dict[str, list[HostItem]]:
        """Return items from seeded hosts matching any of ``key_prefixes``."""
        wanted_ids = set(host_ids)
        result: dict[str, list[HostItem]] = {}
        for host in self.hosts:
            if host.host_id not in wanted_ids:
                continue
            matching = [
                item
                for item in host.items
                if any(item.key.startswith(prefix) for prefix in key_prefixes)
            ]
            if matching:
                result[host.host_id] = matching
        return result

    def resolve_macro(self, host_id: str, macro_name: str) -> str | None:
        """Look up ``macro_name`` on the seeded host's macro map (no template inheritance)."""
        for host in self.hosts:
            if host.host_id == host_id:
                return host.macros.get(macro_name)
        return None

    def health_check(self) -> SourceHealth:
        """Always-healthy stub for tests."""
        return SourceHealth(
            available=True,
            version="fake-1.0",
            latency_ms=0.0,
        )
