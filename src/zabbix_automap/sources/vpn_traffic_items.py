"""VPN tunnel-interface item-key resolver for vpn_localnet servers.

Pure function: given an ``EnrichedHost`` known to be a VPN-tagged server,
decide which two item keys (in / out octets) the ``vpn_localnet_links``
rule should reference for the link's throughput label.

Resolution order (first match wins):

1. Host-level macro ``{$AUTOMAP_VPN_IF}``.
2. OS-type fallback inferred from ``inventory.os``:
     - inventory.os starts with ``windows`` → ``Tunnel0``.
     - otherwise → ``tun0``.

Returns ``net.if.in[<iface>]`` / ``net.if.out[<iface>]`` keys; the SNMP
flavour used for routers is intentionally excluded — VPN endpoints in
the synthetic topology are agent-mode hosts.
"""

from __future__ import annotations

from zabbix_automap.contracts.enriched import EnrichedHost

_VPN_IF_MACRO = "{$AUTOMAP_VPN_IF}"

_LINUX_DEFAULT_VPN_IF = "tun0"
_WINDOWS_DEFAULT_VPN_IF = "Tunnel0"


def _is_windows(host: EnrichedHost) -> bool:
    os_val = host.raw.inventory.get("os", "")
    return os_val.lower().startswith("windows")


def _interface_name(host: EnrichedHost) -> str:
    macro_value = host.raw.macros.get(_VPN_IF_MACRO)
    if macro_value:
        return macro_value
    if _is_windows(host):
        return _WINDOWS_DEFAULT_VPN_IF
    return _LINUX_DEFAULT_VPN_IF


def resolve_vpn_traffic_item_keys(host: EnrichedHost) -> tuple[str, str]:
    """Return ``(in_key, out_key)`` for this host's VPN tunnel interface."""
    iface = _interface_name(host)
    return (f"net.if.in[{iface}]", f"net.if.out[{iface}]")
