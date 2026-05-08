"""Router LAN-interface item-key resolver.

Pure function: given an ``EnrichedHost`` known to be a router, decide which
two item keys (in / out octets) the ``metric_stamping`` rule should reference
on the router→localnet link (the LAN side, distinct from the WAN side
covered by :mod:`wan_items`).

Resolution order (first match wins):

1. Host-level macro ``{$AUTOMAP_LAN_IF}`` — the operator-facing knob,
   identical to the one consulted by :mod:`host_traffic_items` so a single
   macro setting drives both vm/server/hyp eth0 and router LAN keys.
2. OS fallback inferred from ``inventory.os``: ``Tunnel-`` / ``Network`` /
   anything indicating SNMP keeps a sensible default of ``eth1``; agent-mode
   Linux defaults to ``eth1``; Windows defaults to ``Ethernet1``.

Returned keys are always in the agent-style ``net.if.in[<iface>]`` /
``net.if.out[<iface>]`` form because that's what both the synthetic
generator templates and the pusher trapper items use. Real-world MikroTik
deployments that store traffic in ``ifHCInOctets[…]`` need the operator to
add a wrapping calculated/aggregate item under the agent-style key.
"""

from __future__ import annotations

from zabbix_automap.contracts.enriched import EnrichedHost

_LAN_IF_MACRO = "{$AUTOMAP_LAN_IF}"

_LINUX_DEFAULT_LAN_IF = "eth1"
_WINDOWS_DEFAULT_LAN_IF = "Ethernet1"
_SNMP_DEFAULT_LAN_IF = "ether2"


def _is_windows(host: EnrichedHost) -> bool:
    return host.raw.inventory.get("os", "").lower().startswith("windows")


def _is_snmp(host: EnrichedHost) -> bool:
    return "network" in host.raw.inventory.get("os", "").lower()


def _interface_name(host: EnrichedHost) -> str:
    macro_value = host.raw.macros.get(_LAN_IF_MACRO)
    if macro_value:
        return macro_value
    if _is_snmp(host):
        return _SNMP_DEFAULT_LAN_IF
    if _is_windows(host):
        return _WINDOWS_DEFAULT_LAN_IF
    return _LINUX_DEFAULT_LAN_IF


def resolve_router_lan_item_keys(host: EnrichedHost) -> tuple[str, str]:
    """Return ``(in_key, out_key)`` for this router's LAN-side interface."""
    iface = _interface_name(host)
    return (f"net.if.in[{iface}]", f"net.if.out[{iface}]")
