"""ServerGroupFactory — concrete PrimitiveFactory.

Consumes a ``ServerGroupPrimitive`` and creates ``count`` server hosts in
the monitoring system. Honours ``addressing`` (``public`` -> TEST-NET-3,
``private`` -> RFC 1918 ``10.99.99.x``) and propagates the optional
``vpn_localnet`` segment as a ``automap.vpn_localnet`` tag so the builder
side can render the VPN dashed link.
"""

from __future__ import annotations

import itertools

from zabbix_automap.contracts import ServerGroupPrimitive, TopologyPrimitive
from zabbix_automap.generator.factories._ip_alloc import private_ip, public_ip
from zabbix_automap.generator.factories._vpn_ip_alloc import vpn_ip
from zabbix_automap.generator.factories.base import (
    CreatedHost,
    GeneratorContext,
)


def _city_prefix(city: str) -> str:
    return city.lower()[:3]


_PUBLIC_SUBNET = "100.64.0.0/10"
_PRIVATE_SUBNET = "10.99.99.0/24"


class ServerGroupFactory:
    """Generator-side factory for ``ServerGroupPrimitive``."""

    primitive_type: type[TopologyPrimitive] = ServerGroupPrimitive
    _group_counter = itertools.count()

    def generate(self, ctx: GeneratorContext, primitive: TopologyPrimitive) -> list[CreatedHost]:
        """Create ``primitive.count`` server hosts with addressing and optional VPN segment tag."""
        if not isinstance(primitive, ServerGroupPrimitive):
            raise TypeError(
                f"ServerGroupFactory expected ServerGroupPrimitive, got {type(primitive).__name__}"
            )

        city3 = _city_prefix(ctx.city)
        group_id = ctx.writer.ensure_group("Servers")
        group_id_tag = f"{primitive.role}-{ctx.city}"
        group_index = next(ServerGroupFactory._group_counter)

        results: list[CreatedHost] = []
        for i in range(primitive.count):
            hostname = f"{primitive.role}-{city3}-{i:02d}"
            host_id = self._create_one(
                ctx=ctx,
                primitive=primitive,
                hostname=hostname,
                host_index=i,
                group_id=group_id,
                group_id_tag=group_id_tag,
                group_index=group_index,
            )
            results.append(CreatedHost(host_id=host_id, technical_name=hostname))
        return results

    @staticmethod
    def _create_one(
        *,
        ctx: GeneratorContext,
        primitive: ServerGroupPrimitive,
        hostname: str,
        host_index: int,
        group_id: str,
        group_id_tag: str,
        group_index: int,
    ) -> str:
        if primitive.addressing == "public":
            ip = public_ip(group_index=group_index, host_index=host_index)
            subnet = _PUBLIC_SUBNET
        else:
            ip = private_ip(host_index=host_index)
            subnet = _PRIVATE_SUBNET

        inventory = {
            "type": primitive.role,
            "location": ctx.location,
            "site_city": ctx.city,
            "host_networks": subnet,
        }
        macros: dict[str, str] = {
            "{$LINK_IF}": "eth0",
            "{$AUTOMAP_HOST_IF}": "eth0",
        }
        if primitive.addressing == "public":
            macros["{$AUTOMAP_PUBLIC_IF}"] = "eth0"
        if primitive.vpn_localnet is not None:
            macros["{$AUTOMAP_VPN_IF}"] = "tun0"

        tags: dict[str, list[str]] = {
            "automap.primitive": ["server"],
            "automap.group_id": [group_id_tag],
            "automap.addressing": [primitive.addressing],
        }
        if primitive.vpn_localnet is not None:
            tags["automap.vpn_localnet"] = [primitive.vpn_localnet]
            tags["automap.vpn_ip"] = [vpn_ip(primitive.vpn_localnet, host_index)]
        if ctx.client is not None:
            tags["client"] = [ctx.client]

        return ctx.writer.create_host(
            hostname=hostname,
            visible_name=hostname,
            group_ids=[group_id],
            inventory=inventory,
            macros=macros,
            tag_prefix=ctx.tag_prefix,
            ip=ip,
            template_ids=ctx.template_ids_for("linux"),
            tags=tags,
        )
