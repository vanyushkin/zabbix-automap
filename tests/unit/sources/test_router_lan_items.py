from __future__ import annotations

from zabbix_automap.contracts import RawHostFacts
from zabbix_automap.contracts.enriched import EnrichedHost, ResolvedField
from zabbix_automap.sources.router_lan_items import resolve_router_lan_item_keys


def _host(
    *, macros: dict[str, str] | None = None, os_value: str = "", groups: list[str] | None = None
) -> EnrichedHost:
    raw = RawHostFacts(
        source="zabbix",
        host_id="1",
        technical_name="r-x",
        display_name="r-x",
        interfaces=[],
        inventory={"os": os_value} if os_value else {},
        tags={},
        macros=macros or {},
        groups=groups or [],
        items=[],
    )
    return EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value="router", source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        networks=ResolvedField(value=[], source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
    )


def test_uses_AUTOMAP_LAN_IF_macro_when_set() -> None:
    h = _host(macros={"{$AUTOMAP_LAN_IF}": "ens6"})
    assert resolve_router_lan_item_keys(h) == ("net.if.in[ens6]", "net.if.out[ens6]")


def test_linux_default_eth1_when_no_macros() -> None:
    h = _host(os_value="Linux 5.15")
    assert resolve_router_lan_item_keys(h) == ("net.if.in[eth1]", "net.if.out[eth1]")


def test_default_eth1_when_inventory_os_empty() -> None:
    """Synthetic test routers don't carry inventory.os — fallback path must
    still pick eth1, matching what the test pusher creates."""
    h = _host()
    assert resolve_router_lan_item_keys(h) == ("net.if.in[eth1]", "net.if.out[eth1]")


def test_windows_default_Ethernet1() -> None:
    h = _host(os_value="Windows Server 2019")
    assert resolve_router_lan_item_keys(h) == (
        "net.if.in[Ethernet1]",
        "net.if.out[Ethernet1]",
    )


def test_macro_overrides_os_fallback() -> None:
    """Even on Windows the operator macro wins."""
    h = _host(macros={"{$AUTOMAP_LAN_IF}": "lan0"}, os_value="Windows Server 2019")
    assert resolve_router_lan_item_keys(h) == ("net.if.in[lan0]", "net.if.out[lan0]")


def test_mikrotik_group_does_not_force_ifHCInOctets_keys() -> None:
    """The agent-style key flavour is intentional — synthetic templates and
    the pusher both use net.if.in[<iface>] regardless of group naming.
    Real MikroTik shops translate via a calculated item under the same key."""
    h = _host(groups=["MikroTik routers"])
    in_key, _ = resolve_router_lan_item_keys(h)
    assert not in_key.startswith("ifHCInOctets")
    assert in_key.startswith("net.if.in[")


def test_snmp_inventory_falls_back_to_ether2() -> None:
    """Routers whose inventory.os marks them as SNMP devices get ether2 —
    matches what the bundled MikroTik synthetic template publishes and what
    the test pusher creates when factory writes inventory.os correctly."""
    h = _host(os_value="Network device (MikroTik SNMP)")
    assert resolve_router_lan_item_keys(h) == (
        "net.if.in[ether2]",
        "net.if.out[ether2]",
    )


def test_macro_wins_over_snmp_inventory() -> None:
    h = _host(
        macros={"{$AUTOMAP_LAN_IF}": "ether9"},
        os_value="Network device",
    )
    assert resolve_router_lan_item_keys(h) == (
        "net.if.in[ether9]",
        "net.if.out[ether9]",
    )
