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
        if not isinstance(primitive, RouterPrimitive):
            raise TypeError(
                f"RouterFactory expected RouterPrimitive, got {type(primitive).__name__}"
            )

        city3 = _city_prefix(ctx.city)
        hostname = f"router-{city3}-{primitive.index:02d}"

        # Interface macros depend on the OS personality.
        if primitive.os_type == "snmp":
            macros: dict[str, str] = {
                "{$LINK_IF}": "ether1",
                "{$LINK_LAN_IF}": "ether2",
            }
        else:
            macros = {"{$LINK_IF}": "eth0", "{$LINK_LAN_IF}": "eth1"}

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

        inventory = {
            "type": "router",
            "location": ctx.location,
            "site_city": ctx.city,
            "host_networks": ",".join(primitive.networks),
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
