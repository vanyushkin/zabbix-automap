from __future__ import annotations

from zabbix_automap.contracts import RawHostFacts
from zabbix_automap.contracts.enriched import EnrichedHost, ResolvedField
from zabbix_automap.sources.host_traffic_items import resolve_host_traffic_item_keys


def _host(
    *,
    macros: dict[str, str] | None = None,
    groups: list[str] | None = None,
    os_value: str = "",
    role: str = "vm",
) -> EnrichedHost:
    raw = RawHostFacts(
        source="zabbix",
        host_id="1",
        technical_name="vm-x",
        display_name="vm-x",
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
        role=ResolvedField(value=role, source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        networks=ResolvedField(value=[], source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
    )


def test_uses_AUTOMAP_HOST_IF_macro_when_set() -> None:
    h = _host(macros={"{$AUTOMAP_HOST_IF}": "ens5"})
    assert resolve_host_traffic_item_keys(h) == ("net.if.in[ens5]", "net.if.out[ens5]")


def test_falls_back_to_AUTOMAP_LAN_IF_when_HOST_IF_absent() -> None:
    h = _host(macros={"{$AUTOMAP_LAN_IF}": "eth1"})
    assert resolve_host_traffic_item_keys(h) == ("net.if.in[eth1]", "net.if.out[eth1]")


def test_linux_default_eth0_when_no_macros() -> None:
    h = _host(os_value="Linux 5.15")
    assert resolve_host_traffic_item_keys(h) == ("net.if.in[eth0]", "net.if.out[eth0]")


def test_windows_default_Ethernet0() -> None:
    h = _host(os_value="Windows Server 2019")
    assert resolve_host_traffic_item_keys(h) == ("net.if.in[Ethernet0]", "net.if.out[Ethernet0]")


def test_snmp_uses_ifHCInOctets_keys_with_ether1() -> None:
    h = _host(groups=["MikroTik routers"])
    assert resolve_host_traffic_item_keys(h) == (
        "ifHCInOctets[ether1]",
        "ifHCOutOctets[ether1]",
    )


def test_snmp_with_AUTOMAP_HOST_IF_macro_uses_macro_value() -> None:
    h = _host(macros={"{$AUTOMAP_HOST_IF}": "ether2"}, groups=["MikroTik core"])
    assert resolve_host_traffic_item_keys(h) == (
        "ifHCInOctets[ether2]",
        "ifHCOutOctets[ether2]",
    )
