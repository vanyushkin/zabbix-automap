"""ClientScope — multi-tenant filter for the topology pipeline."""

from __future__ import annotations

from zabbix_automap.contracts import EnrichedHost


class ClientScope:
    """Filter EnrichedHost lists by client membership for per-client maps.

    All methods are stateless and static. Callers pass the full enriched-host
    list and either filter it for a specific client or discover the clients
    present in the dataset.
    """

    @staticmethod
    def filter_for_client(hosts: list[EnrichedHost], client: str) -> list[EnrichedHost]:
        """Return hosts where `client` is in their resolved clients set."""
        return [h for h in hosts if client in h.clients.value]

    @staticmethod
    def discover_clients(hosts: list[EnrichedHost]) -> set[str]:
        """Return the set of all clients claimed by at least one host."""
        return {c for h in hosts for c in h.clients.value}

    @staticmethod
    def unclaimed_hosts(hosts: list[EnrichedHost]) -> list[EnrichedHost]:
        """Return hosts with empty clients set (visible only in admin/unscoped maps)."""
        return [h for h in hosts if not h.clients.value]
