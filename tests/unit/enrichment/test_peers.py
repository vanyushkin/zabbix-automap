from __future__ import annotations

from zabbix_automap.enrichment.peers import PeerResolver, PeerResolverConfig

from tests.fixtures.monitoring import build_facts


def test_resolves_multiple_macro_peers() -> None:
    resolver = PeerResolver(PeerResolverConfig())
    host = build_facts(
        macros={
            "{$AUTOMAP_PEER}": "router-spb",
            "{$AUTOMAP_PEER_2}": "router-fra",
        }
    )
    peers = resolver.resolve(host)
    assert len(peers) == 2
    assert peers[0].value == "router-spb"
    assert peers[1].value == "router-fra"


def test_inventory_csv_fallback() -> None:
    resolver = PeerResolver(PeerResolverConfig(inventory_field="notes"))
    host = build_facts(inventory={"notes": "router-a, router-b, router-c"})
    peers = resolver.resolve(host)
    assert len(peers) == 3
    assert {p.value for p in peers} == {"router-a", "router-b", "router-c"}


def test_macros_take_precedence_in_order() -> None:
    resolver = PeerResolver(
        PeerResolverConfig(inventory_field="notes")
    )
    host = build_facts(
        macros={"{$AUTOMAP_PEER}": "macro-peer"},
        inventory={"notes": "inv-peer"},
    )
    peers = resolver.resolve(host)
    assert len(peers) == 2
    assert peers[0].value == "macro-peer"
    assert peers[0].confidence == 0.9
    assert peers[1].value == "inv-peer"
    assert peers[1].confidence == 0.7


def test_no_peers_returns_empty_list() -> None:
    resolver = PeerResolver(PeerResolverConfig())
    host = build_facts()
    assert resolver.resolve(host) == []
