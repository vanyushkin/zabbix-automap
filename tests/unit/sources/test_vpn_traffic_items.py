from __future__ import annotations

from zabbix_automap.contracts import RawHostFacts
from zabbix_automap.contracts.enriched import EnrichedHost, ResolvedField
from zabbix_automap.sources.vpn_traffic_items import resolve_vpn_traffic_item_keys


def _host(*, macros: dict[str, str] | None = None,
          os_value: str = "") -> EnrichedHost:
    raw = RawHostFacts(
        source="zabbix",
        host_id="1",
        technical_name="vm-x",
        display_name="vm-x",
        interfaces=[],
        inventory={"os": os_value} if os_value else {},
        tags={},
        macros=macros or {},
        groups=[],
        items=[],
    )
    return EnrichedHost(
        raw=raw,
        location=None, city=None,
        role=ResolvedField(value="server", source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        networks=ResolvedField(value=[], source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
    )


def test_uses_AUTOMAP_VPN_IF_macro_when_set() -> None:
    h = _host(macros={"{$AUTOMAP_VPN_IF}": "wg0"})
    assert resolve_vpn_traffic_item_keys(h) == ("net.if.in[wg0]", "net.if.out[wg0]")


def test_linux_default_tun0() -> None:
    h = _host(os_value="Linux 5.15")
    assert resolve_vpn_traffic_item_keys(h) == ("net.if.in[tun0]", "net.if.out[tun0]")


def test_windows_default_Tunnel0() -> None:
    h = _host(os_value="Windows Server 2019")
    assert resolve_vpn_traffic_item_keys(h) == (
        "net.if.in[Tunnel0]",
        "net.if.out[Tunnel0]",
    )
