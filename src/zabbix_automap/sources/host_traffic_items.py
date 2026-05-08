"""Host LAN-interface item-key resolver.

Pure function: given an ``EnrichedHost`` whose role can host a NODE-placement
link (vm/server/hypervisor), decide which two item keys (in / out octets) the
``host_metric_stamping`` rule should reference on the host's icon label.

Resolution order (first match wins):

1. Host-level macro ``{$AUTOMAP_HOST_IF}``.
2. Host-level macro ``{$AUTOMAP_LAN_IF}`` (legacy alias used by router
   factories — reused so factories don't need to set two macros).
3. OS-type fallback inferred from ``inventory.os`` and host groups:
     - groups contain ``MikroTik`` → ``ether1`` (SNMP keys
       ``ifHCInOctets[]/Out``).
     - inventory.os starts with ``windows`` → ``Ethernet0``
       (``net.if.in[]/out[]``).
     - otherwise → ``eth0`` (``net.if.in[]/out[]``).
"""

from __future__ import annotations

from zabbix_automap.contracts.enriched import EnrichedHost

_HOST_IF_MACRO = "{$AUTOMAP_HOST_IF}"
_LAN_IF_MACRO = "{$AUTOMAP_LAN_IF}"

_LINUX_DEFAULT_IF = "eth0"
_WINDOWS_DEFAULT_IF = "Ethernet0"
_MIKROTIK_DEFAULT_IF = "ether1"

_MIKROTIK_GROUP_HINT = "MikroTik"


def _is_mikrotik_snmp(host: EnrichedHost) -> bool:
    return any(_MIKROTIK_GROUP_HINT in g for g in host.raw.groups)


def _is_windows(host: EnrichedHost) -> bool:
    os_val = host.raw.inventory.get("os", "")
    return os_val.lower().startswith("windows")


def _interface_name(host: EnrichedHost) -> str:
    macro_value = host.raw.macros.get(_HOST_IF_MACRO) or host.raw.macros.get(_LAN_IF_MACRO)
    if macro_value:
        return macro_value
    if _is_mikrotik_snmp(host):
        return _MIKROTIK_DEFAULT_IF
    if _is_windows(host):
        return _WINDOWS_DEFAULT_IF
    return _LINUX_DEFAULT_IF


def resolve_host_traffic_item_keys(host: EnrichedHost) -> tuple[str, str]:
    """Return ``(in_key, out_key)`` for this host's primary LAN interface."""
    iface = _interface_name(host)
    if _is_mikrotik_snmp(host):
        return (f"ifHCInOctets[{iface}]", f"ifHCOutOctets[{iface}]")
    return (f"net.if.in[{iface}]", f"net.if.out[{iface}]")
