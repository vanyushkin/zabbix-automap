"""resolve_wan_item_keys: macro chain + os-inventory fallback."""

from __future__ import annotations

from zabbix_automap.contracts import RawHostFacts, ResolvedField
from zabbix_automap.contracts.enriched import EnrichedHost
from zabbix_automap.sources.wan_items import resolve_wan_item_keys


def _enriched(*, macros: dict[str, str] | None = None, os_value: str = "") -> EnrichedHost:
    raw = RawHostFacts(
        source="zabbix",
        host_id="1",
        technical_name="t",
        display_name="d",
        interfaces=[],
        inventory={"os": os_value} if os_value else {},
        tags={},
        macros=macros or {},
        groups=[],
        items=[],
    )
    return EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value="router", source="x", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="x", confidence=1.0),
        networks=ResolvedField(value=[], source="x", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="x", confidence=1.0),
    )


def test_macro_overrides_os_default() -> None:
    h = _enriched(macros={"{$AUTOMAP_WAN_IF}": "ens5"}, os_value="Linux")
    assert resolve_wan_item_keys(h) == ("net.if.in[ens5]", "net.if.out[ens5]")


def test_linux_default_eth0() -> None:
    h = _enriched(os_value="Linux 5.15")
    assert resolve_wan_item_keys(h) == ("net.if.in[eth0]", "net.if.out[eth0]")


def test_default_eth0_when_inventory_os_empty() -> None:
    """Bare hosts without inventory.os fall through to Linux defaults."""
    h = _enriched()
    assert resolve_wan_item_keys(h) == ("net.if.in[eth0]", "net.if.out[eth0]")


def test_windows_default_Ethernet0() -> None:
    h = _enriched(os_value="Windows Server 2019")
    assert resolve_wan_item_keys(h) == ("net.if.in[Ethernet0]", "net.if.out[Ethernet0]")


def test_snmp_default_ether1_via_inventory() -> None:
    """Routers tagged as SNMP devices via inventory.os get ether1, matching
    what the bundled MikroTik synthetic template publishes."""
    h = _enriched(os_value="Network device (MikroTik SNMP)")
    assert resolve_wan_item_keys(h) == ("net.if.in[ether1]", "net.if.out[ether1]")


def test_returns_agent_style_keys_even_for_snmp() -> None:
    """ifHCInOctets[…] is intentionally NOT used — the synthetic template
    publishes net.if.in[<iface>] regardless of OS; real MikroTik shops
    republish via a calculated item under the same key."""
    h = _enriched(os_value="Network device")
    in_key, out_key = resolve_wan_item_keys(h)
    assert in_key.startswith("net.if.in[")
    assert out_key.startswith("net.if.out[")


def test_macro_wins_over_snmp_inventory() -> None:
    h = _enriched(
        macros={"{$AUTOMAP_WAN_IF}": "ether7"},
        os_value="Network device",
    )
    assert resolve_wan_item_keys(h) == ("net.if.in[ether7]", "net.if.out[ether7]")
