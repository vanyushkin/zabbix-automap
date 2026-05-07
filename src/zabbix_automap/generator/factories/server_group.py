"""ServerGroupFactory — second concrete PrimitiveFactory.

Replaces ``generator/topology/server_group.py:ServerGroup``. Consumes a
``ServerGroupPrimitive`` and creates ``count`` server hosts in the monitoring
system via ``ctx.writer``.
"""

from __future__ import annotations

from zabbix_automap.contracts import ServerGroupPrimitive, TopologyPrimitive
from zabbix_automap.generator.factories.base import (
    CreatedHost,
    GeneratorContext,
)


def _city_prefix(city: str) -> str:
    """First three lowercase letters of the city name (hostname-safe slug)."""
    return city.lower()[:3]


class ServerGroupFactory:
    """Generator-side factory for ``ServerGroupPrimitive``.

    Stamps every created host with ``automap.primitive=server`` and a
    stable ``automap.group_id=<role>-<city>`` so the round-trip Builder
    rules can detect the primitive shape and group hosts back together.
    """

    primitive_type: type[TopologyPrimitive] = ServerGroupPrimitive

    def generate(self, ctx: GeneratorContext, primitive: TopologyPrimitive) -> list[CreatedHost]:
        if not isinstance(primitive, ServerGroupPrimitive):
            raise TypeError(
                f"ServerGroupFactory expected ServerGroupPrimitive, got {type(primitive).__name__}"
            )

        city3 = _city_prefix(ctx.city)
        group_id = ctx.writer.ensure_group("Servers")
        group_id_tag = f"{primitive.role}-{ctx.city}"

        results: list[CreatedHost] = []
        for i in range(primitive.count):
            hostname = f"{primitive.role}-{city3}-{i:02d}"
            inventory = {
                "type": primitive.role,
                "location": ctx.location,
                "site_city": ctx.city,
                "host_networks": "",
            }
            macros = {"{$LINK_IF}": "eth0"}
            tags: dict[str, list[str]] = {
                "automap.primitive": ["server"],
                "automap.group_id": [group_id_tag],
            }
            if ctx.client is not None:
                tags["client"] = [ctx.client]

            host_id = ctx.writer.create_host(
                hostname=hostname,
                visible_name=hostname,
                group_ids=[group_id],
                inventory=inventory,
                macros=macros,
                tag_prefix=ctx.tag_prefix,
                ip=f"10.99.99.{i + 1}",
                template_ids=[],
                tags=tags,
            )
            results.append(CreatedHost(host_id=host_id, technical_name=hostname))
        return results
