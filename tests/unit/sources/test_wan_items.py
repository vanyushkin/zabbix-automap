"""resolve_wan_item_keys: macro overrides template default."""

from __future__ import annotations

from zabbix_automap.contracts import RawHostFacts, ResolvedField
from zabbix_automap.contracts.enriched import EnrichedHost
from zabbix_automap.sources.wan_items import resolve_wan_item_keys


def _enriched(*, role: str, macros: dict[str, str], groups: list[str]) -> EnrichedHost:
    raw = RawHostFacts(
        source="zabbix",
        host_id="1",
        technical_name="t",
        display_name="d",
        interfaces=[],
        inventory={},
        tags={},
        macros=macros,
        groups=groups,
        items=[],
    )
    return EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value=role, source="x", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="x", confidence=1.0),
        networks=ResolvedField(value=[], source="x", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="x", confidence=1.0),
    )


def test_macro_overrides_template_default_linux() -> None:
    h = _enriched(
        role="router",
        macros={"{$AUTOMAP_WAN_IF}": "ether2"},
        groups=["Templates/OS"],
    )
    assert resolve_wan_item_keys(h) == ("net.if.in[ether2]", "net.if.out[ether2]")


def test_template_default_linux() -> None:
    h = _enriched(role="router", macros={}, groups=["Templates/OS"])
    assert resolve_wan_item_keys(h) == ("net.if.in[eth0]", "net.if.out[eth0]")


def test_template_default_mikrotik_snmp() -> None:
    h = _enriched(role="router", macros={}, groups=["Templates/MikroTik SNMP"])
    assert resolve_wan_item_keys(h) == (
        "ifHCInOctets[ether1]",
        "ifHCOutOctets[ether1]",
    )


def test_macro_overrides_template_default_mikrotik() -> None:
    h = _enriched(
        role="router",
        macros={"{$AUTOMAP_WAN_IF}": "ether5"},
        groups=["Templates/MikroTik SNMP"],
    )
    assert resolve_wan_item_keys(h) == (
        "ifHCInOctets[ether5]",
        "ifHCOutOctets[ether5]",
    )
