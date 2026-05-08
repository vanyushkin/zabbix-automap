"""WAN item-key resolver for routers.

Pure function: given an ``EnrichedHost`` known to be a router, decide which
two item keys (in / out octets) the metric_stamping rule should reference
on the router-to-internet:wan link.

Resolution order (first match wins):

1. Host-level macro ``{$AUTOMAP_WAN_IF}``: substitutes into the template-
   default key pattern (``net.if.in[<wan_if>]`` for Linux,
   ``ifHCInOctets[<wan_if>]`` for MikroTik SNMP).
2. Template default: Linux -> eth0, MikroTik SNMP -> ether1.
"""

from __future__ import annotations

from zabbix_automap.contracts.enriched import EnrichedHost

_WAN_IF_MACRO = "{$AUTOMAP_WAN_IF}"

_LINUX_DEFAULT_IF = "eth0"
_MIKROTIK_DEFAULT_IF = "ether1"

_MIKROTIK_GROUP_HINT = "MikroTik"


def _is_mikrotik_snmp(host: EnrichedHost) -> bool:
    return any(_MIKROTIK_GROUP_HINT in g for g in host.raw.groups)


def _wan_if(host: EnrichedHost) -> str:
    macro_value = host.raw.macros.get(_WAN_IF_MACRO)
    if macro_value:
        return macro_value
    if _is_mikrotik_snmp(host):
        return _MIKROTIK_DEFAULT_IF
    return _LINUX_DEFAULT_IF


def resolve_wan_item_keys(host: EnrichedHost) -> tuple[str, str]:
    """Return ``(in_key, out_key)`` for this router's WAN interface."""
    wan_if = _wan_if(host)
    if _is_mikrotik_snmp(host):
        return (f"ifHCInOctets[{wan_if}]", f"ifHCOutOctets[{wan_if}]")
    return (f"net.if.in[{wan_if}]", f"net.if.out[{wan_if}]")
