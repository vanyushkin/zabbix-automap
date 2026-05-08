"""Router LAN-interface item-key resolver.

Pure function: given an ``EnrichedHost`` known to be a router, decide which
two item keys (in / out octets) the ``metric_stamping`` rule should reference
on the router→localnet link (the LAN side of the router, distinct from the
WAN side covered by :mod:`wan_items`).

Resolution order (first match wins):

1. Host-level macro ``{$LINK_LAN_IF}``.
2. SNMP fallback when the host group hint mentions ``MikroTik`` —
   ``ether2`` with ``ifHCInOctets[]/Out`` keys.
3. Linux/agent fallback — ``eth1`` with ``net.if.in[]/out[]`` keys.

The split between WAN (``wan_items``) and LAN (``router_lan_items``) lets
operators show distinct uplink and downlink throughput on the router→
internet:wan and router→localnet links respectively.
"""

from __future__ import annotations

from zabbix_automap.contracts.enriched import EnrichedHost

_LAN_IF_MACRO = "{$LINK_LAN_IF}"

_LINUX_DEFAULT_LAN_IF = "eth1"
_MIKROTIK_DEFAULT_LAN_IF = "ether2"

_MIKROTIK_GROUP_HINT = "MikroTik"


def _is_mikrotik_snmp(host: EnrichedHost) -> bool:
    return any(_MIKROTIK_GROUP_HINT in g for g in host.raw.groups)


def _interface_name(host: EnrichedHost) -> str:
    macro_value = host.raw.macros.get(_LAN_IF_MACRO)
    if macro_value:
        return macro_value
    if _is_mikrotik_snmp(host):
        return _MIKROTIK_DEFAULT_LAN_IF
    return _LINUX_DEFAULT_LAN_IF


def resolve_router_lan_item_keys(host: EnrichedHost) -> tuple[str, str]:
    """Return ``(in_key, out_key)`` for this router's LAN-side interface."""
    iface = _interface_name(host)
    if _is_mikrotik_snmp(host):
        return (f"ifHCInOctets[{iface}]", f"ifHCOutOctets[{iface}]")
    return (f"net.if.in[{iface}]", f"net.if.out[{iface}]")
