"""RouterFactory — first concrete PrimitiveFactory.

Replaces ``generator/topology/router.py:RouterNode``. Consumes a
``RouterPrimitive`` from the canonical topology vocabulary and creates ONE
router host in the monitoring system via ``ctx.writer``.
"""

from __future__ import annotations

from zabbix_automap.contracts import RouterPrimitive, TopologyPrimitive
from zabbix_automap.generator.factories.base import (
    CreatedHost,
    GeneratorContext,
)


def _city_prefix(city: str) -> str:
    """First three lowercase letters of the city name (hostname-safe slug)."""
    return city.lower()[:3]


class RouterFactory:
    """Generator-side factory for ``RouterPrimitive``.

    Stamps every created router with ``automap.primitive=router`` (and
    ``client=<ctx.client>`` when scoped to a client) so the round-trip
    Builder rules can detect the primitive shape later.
    """

    primitive_type: type[TopologyPrimitive] = RouterPrimitive

    def generate(self, ctx: GeneratorContext, primitive: TopologyPrimitive) -> list[CreatedHost]:
        """Create a single router host with WAN/LAN interface macros and peer wiring."""
        if not isinstance(primitive, RouterPrimitive):
            raise TypeError(
                f"RouterFactory expected RouterPrimitive, got {type(primitive).__name__}"
            )

        city3 = _city_prefix(ctx.city)
        hostname = f"router-{city3}-{primitive.index:02d}"

        # Interface macros depend on the OS personality. The {$AUTOMAP_*_IF}
        # pair is the operator-facing chain consulted by wan_items and
        # router_lan_items resolvers; {$LINK_*} stays as the legacy
        # generator-internal alias so older detectors keep working.
        if primitive.os_type == "snmp":
            wan_iface, lan_iface = "ether1", "ether2"
            os_inventory = "Network device (MikroTik SNMP)"
        else:
            wan_iface, lan_iface = "eth0", "eth1"
            os_inventory = "Linux"
        macros: dict[str, str] = {
            "{$LINK_IF}": wan_iface,
            "{$LINK_LAN_IF}": lan_iface,
            "{$AUTOMAP_WAN_IF}": wan_iface,
            "{$AUTOMAP_LAN_IF}": lan_iface,
        }

        # Peer router macros: {$AUTOMAP_PEER}, {$AUTOMAP_PEER_2}, ...
        # Convention: a city's primary router is index 0, so the peer router
        # name is router-<city3>-00.
        for i, peer_city in enumerate(primitive.peer_cities):
            peer_router = f"router-{_city_prefix(peer_city)}-00"
            key = "{$AUTOMAP_PEER}" if i == 0 else f"{{$AUTOMAP_PEER_{i + 1}}}"
            macros[key] = peer_router

        # Tags so Builder rules can round-trip detect this primitive.
        tags: dict[str, list[str]] = {"automap.primitive": ["router"]}
        if ctx.client is not None:
            tags["client"] = [ctx.client]

        # inventory.os is what MetricsPusher._os_type() reads to pick the
        # right interface name set when creating trapper items. Keep it in
        # sync with wan_items / router_lan_items resolvers so both ends
        # agree on which interface the synthetic data lives on.
        inventory = {
            "type": "router",
            "location": ctx.location,
            "site_city": ctx.city,
            "host_networks": ",".join(primitive.networks),
            "os": os_inventory,
        }

        group_id = ctx.writer.ensure_group("Routers")
        # IP is an RFC 5737 documentation placeholder. A real IP allocator
        # will replace this when Phase 5 wiring lands; the network the host
        # truly belongs to is encoded in `inventory.host_networks`.
        host_id = ctx.writer.create_host(
            hostname=hostname,
            visible_name=hostname,
            group_ids=[group_id],
            inventory=inventory,
            macros=macros,
            tag_prefix=ctx.tag_prefix,
            ip=f"203.0.113.{primitive.index + 1}",
            template_ids=ctx.template_ids_for(primitive.os_type),
            tags=tags,
        )
        return [CreatedHost(host_id=host_id, technical_name=hostname)]
