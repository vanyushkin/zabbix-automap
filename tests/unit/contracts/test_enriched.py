from __future__ import annotations

from zabbix_automap.contracts.enriched import EnrichedHost, ResolvedField
from zabbix_automap.contracts.facts import RawHostFacts


def _facts() -> RawHostFacts:
    return RawHostFacts(
        source="test",
        host_id="1",
        technical_name="host",
        display_name="host",
    )


class TestResolvedField:
    def test_construction(self) -> None:
        rf: ResolvedField[str] = ResolvedField(
            value="Moscow", source="inventory.site_city", confidence=0.9
        )
        assert rf.value == "Moscow"
        assert rf.source == "inventory.site_city"
        assert rf.confidence == 0.9
        assert rf.detail == ""

    def test_with_detail(self) -> None:
        rf = ResolvedField(value=42, source="test", confidence=1.0, detail="from override")
        assert rf.detail == "from override"

    def test_generic_for_set(self) -> None:
        rf: ResolvedField[frozenset[str]] = ResolvedField(
            value=frozenset({"a", "b"}), source="tag.client", confidence=0.9
        )
        assert "a" in rf.value
        assert "b" in rf.value


class TestEnrichedHost:
    def test_construction_minimal(self) -> None:
        host = EnrichedHost(
            raw=_facts(),
            location=None,
            city=None,
            role=None,
            segment=None,
            clients=ResolvedField(value=frozenset(), source="default", confidence=0.1),
            networks=ResolvedField(value=[], source="default", confidence=0.1),
            peers=ResolvedField(value=frozenset(), source="default", confidence=0.1),
        )
        assert host.raw.host_id == "1"
        assert host.clients.value == frozenset()
        assert host.peers.value == frozenset()
        assert host.extras == {}

    def test_full_construction(self) -> None:
        host = EnrichedHost(
            raw=_facts(),
            location=ResolvedField(value="Russia", source="inventory.location", confidence=0.9),
            city=ResolvedField(value="Moscow", source="inventory.site_city", confidence=0.9),
            role=ResolvedField(value="router", source="host_group", confidence=0.7),
            segment=None,
            clients=ResolvedField(value=frozenset({"acme"}), source="tag.client", confidence=0.9),
            networks=ResolvedField(
                value=["10.0.0.0/24"], source="inventory.host_networks", confidence=0.9
            ),
            peers=ResolvedField(
                value=frozenset({"router-spb"}),
                source="macro.AUTOMAP_PEER",
                confidence=0.8,
            ),
            extras={
                "internet_facing": ResolvedField(
                    value="true", source="tag.internet_facing", confidence=0.9
                ),
            },
        )
        assert host.role is not None
        assert host.role.value == "router"
        assert "internet_facing" in host.extras
        assert host.peers.value == frozenset({"router-spb"})
