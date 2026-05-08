from __future__ import annotations

from zabbix_automap.contracts.enriched import EnrichedHost, ResolvedExtras, ResolvedField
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


class TestResolvedExtras:
    def test_as_str_returns_string_value(self) -> None:
        extras: dict[str, ResolvedField[object]] = {
            "internet_facing": ResolvedField(value="true", source="tag", confidence=1.0)
        }
        view = ResolvedExtras(extras)
        assert view.as_str("internet_facing") == "true"
        assert view.as_str("missing") is None

    def test_as_str_returns_none_for_non_string(self) -> None:
        view = ResolvedExtras({"x": ResolvedField(value=42, source="t", confidence=1.0)})
        assert view.as_str("x") is None

    def test_as_int_parses_numeric_strings(self) -> None:
        view = ResolvedExtras({"n": ResolvedField(value="42", source="t", confidence=1.0)})
        assert view.as_int("n") == 42
        assert view.as_int("missing") is None

    def test_as_bool_handles_truthy_strings(self) -> None:
        view = ResolvedExtras(
            {
                "yes": ResolvedField(value="true", source="t", confidence=1.0),
                "no": ResolvedField(value="false", source="t", confidence=1.0),
                "garbage": ResolvedField(value="maybe", source="t", confidence=1.0),
            }
        )
        assert view.as_bool("yes") is True
        assert view.as_bool("no") is False
        assert view.as_bool("garbage") is None
