from __future__ import annotations

from zabbix_automap.contracts import HostItem, RawHostFacts
from zabbix_automap.sources.base import HostQuery, MonitoringSource, SourceHealth


class TestHostQuery:
    def test_default_construction(self) -> None:
        q = HostQuery()
        assert q.groups is None
        assert q.tags is None
        assert q.status == "enabled"
        assert q.additional_filters == {}

    def test_with_filters(self) -> None:
        q = HostQuery(groups=["Routers"], tags={"client": ["acme"]})
        assert q.groups == ["Routers"]
        assert q.tags == {"client": ["acme"]}


class TestSourceHealth:
    def test_construction_healthy(self) -> None:
        h = SourceHealth(available=True, version="7.2", latency_ms=12.5)
        assert h.available is True
        assert h.error is None

    def test_construction_unhealthy(self) -> None:
        h = SourceHealth(available=False, version="", latency_ms=0.0, error="conn refused")
        assert h.error == "conn refused"


def test_protocol_runtime_checkable() -> None:
    """Verify MonitoringSource accepts a duck-typed implementation."""

    class StubSource:
        name: str = "stub"

        def fetch_hosts(self, _query: HostQuery) -> list[RawHostFacts]:
            return []

        def fetch_items(
            self, _host_ids: list[str], _key_prefixes: list[str]
        ) -> dict[str, list[HostItem]]:
            return {}

        def resolve_macro(self, _host_id: str, _macro_name: str) -> str | None:
            return None

        def health_check(self) -> SourceHealth:
            return SourceHealth(available=True, version="stub", latency_ms=0.0)

    assert isinstance(StubSource(), MonitoringSource)
