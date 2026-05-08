"""WAN item-key resolver for routers.

Pure function: given an ``EnrichedHost`` known to be a router, decide which
two item keys (in / out octets) the ``metric_stamping`` rule should
reference on the router-to-internet:wan link.

Resolution order (first match wins):

1. Host-level macro ``{$AUTOMAP_WAN_IF}`` — operator-facing knob.
2. ``inventory.os`` hint: ``windows*`` → ``Ethernet0``; anything containing
   ``network`` (the SNMP signal in the synthetic generator) → ``ether1``;
   otherwise ``eth0``.

Returned keys are always agent-style ``net.if.in[<iface>]`` /
``net.if.out[<iface>]`` because the bundled MikroTik SNMP template and the
test pusher both publish under that pattern. Real-world deployments using
``ifHCInOctets[…]`` need a calculated/aggregate item republished under the
agent-style key — a documented operator step.
"""

from __future__ import annotations

from zabbix_automap.contracts.enriched import EnrichedHost

_WAN_IF_MACRO = "{$AUTOMAP_WAN_IF}"

_LINUX_DEFAULT_IF = "eth0"
_WINDOWS_DEFAULT_IF = "Ethernet0"
_SNMP_DEFAULT_IF = "ether1"


def _is_windows(host: EnrichedHost) -> bool:
    return host.raw.inventory.get("os", "").lower().startswith("windows")


def _is_snmp(host: EnrichedHost) -> bool:
    return "network" in host.raw.inventory.get("os", "").lower()


def _wan_if(host: EnrichedHost) -> str:
    macro_value = host.raw.macros.get(_WAN_IF_MACRO)
    if macro_value:
        return macro_value
    if _is_snmp(host):
        return _SNMP_DEFAULT_IF
    if _is_windows(host):
        return _WINDOWS_DEFAULT_IF
    return _LINUX_DEFAULT_IF


def resolve_wan_item_keys(host: EnrichedHost) -> tuple[str, str]:
    """Return ``(in_key, out_key)`` for this router's WAN interface."""
    wan_if = _wan_if(host)
    return (f"net.if.in[{wan_if}]", f"net.if.out[{wan_if}]")
