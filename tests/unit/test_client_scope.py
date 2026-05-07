"""Tests for ClientScope multi-tenant filter."""

from __future__ import annotations

from tests.fixtures.enriched_hosts import build_enriched
from zabbix_automap.client_scope import ClientScope


class TestFilterForClient:
    """Tests for ClientScope.filter_for_client."""

    def test_returns_hosts_with_matching_client(self) -> None:
        """Return only hosts that claim the requested client."""
        h1 = build_enriched(host_id="1", clients=frozenset({"acme"}))
        h2 = build_enriched(host_id="2", clients=frozenset({"globex"}))
        h3 = build_enriched(host_id="3", clients=frozenset({"acme", "globex"}))
        result = ClientScope.filter_for_client([h1, h2, h3], "acme")
        ids = {h.raw.host_id for h in result}
        assert ids == {"1", "3"}

    def test_returns_empty_for_unknown_client(self) -> None:
        """Return empty list when client is not claimed by any host."""
        h = build_enriched(host_id="1", clients=frozenset({"acme"}))
        assert ClientScope.filter_for_client([h], "globex") == []

    def test_skips_unclaimed_hosts(self) -> None:
        """Return empty list when filtering unclaimed hosts."""
        h = build_enriched(host_id="1", clients=frozenset())
        assert ClientScope.filter_for_client([h], "acme") == []

    def test_empty_list(self) -> None:
        """Return empty list when input is empty."""
        assert ClientScope.filter_for_client([], "acme") == []


class TestDiscoverClients:
    """Tests for ClientScope.discover_clients."""

    def test_collects_all_clients(self) -> None:
        """Discover all unique clients across all hosts."""
        h1 = build_enriched(host_id="1", clients=frozenset({"acme"}))
        h2 = build_enriched(host_id="2", clients=frozenset({"globex", "third"}))
        h3 = build_enriched(host_id="3", clients=frozenset({"acme", "third"}))
        assert ClientScope.discover_clients([h1, h2, h3]) == {"acme", "globex", "third"}

    def test_empty_list_returns_empty_set(self) -> None:
        """Return empty set when input is empty."""
        assert ClientScope.discover_clients([]) == set()

    def test_unclaimed_hosts_yield_no_clients(self) -> None:
        """Unclaimed hosts contribute nothing to discovered clients."""
        h = build_enriched(host_id="1", clients=frozenset())
        assert ClientScope.discover_clients([h]) == set()


class TestUnclaimedHosts:
    """Tests for ClientScope.unclaimed_hosts."""

    def test_returns_hosts_with_empty_clients(self) -> None:
        """Return only hosts with empty clients set."""
        h1 = build_enriched(host_id="1", clients=frozenset())
        h2 = build_enriched(host_id="2", clients=frozenset({"acme"}))
        h3 = build_enriched(host_id="3", clients=frozenset())
        result = ClientScope.unclaimed_hosts([h1, h2, h3])
        ids = {h.raw.host_id for h in result}
        assert ids == {"1", "3"}

    def test_empty_list(self) -> None:
        """Return empty list when input is empty."""
        assert ClientScope.unclaimed_hosts([]) == []

    def test_all_claimed_returns_empty(self) -> None:
        """Return empty list when all hosts are claimed."""
        h = build_enriched(host_id="1", clients=frozenset({"acme"}))
        assert ClientScope.unclaimed_hosts([h]) == []
