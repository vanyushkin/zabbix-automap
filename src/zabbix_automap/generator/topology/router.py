from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from zabbix_automap.generator.topology.base import GenerateContext


@dataclass
class RouterNode:
    peer_names: list[str] = field(default_factory=list)
    index: int = 0
    os_type: Literal["linux", "snmp"] = "linux"
    host_networks: list[str] = field(default_factory=list)

    def generate(self, ctx: GenerateContext) -> list[str]:
        router_group_id = ctx.factory.ensure_group("Routers")
        city_prefix = ctx.city.lower()[:3]
        hostname = f"router-{city_prefix}-{self.index:02d}"
        os = self.os_type
        tmpl_id = ctx.template_ids.get(os)
        macros: dict[str, str] = {}
        for i, name in enumerate(self.peer_names):
            key = "{$AUTOMAP_PEER}" if i == 0 else f"{{$AUTOMAP_PEER_{i + 1}}}"
            macros[key] = name
        macros["{$LINK_IF}"] = "ether1" if os == "snmp" else "eth0"
        macros["{$LINK_LAN_IF}"] = "ether2" if os == "snmp" else "eth1"
        visible = hostname
        inventory_os = "Network Device" if os == "snmp" else "Linux"
        hostid = ctx.factory.create_host(
            hostname=hostname,
            visible_name=visible,
            group_ids=[router_group_id],
            inventory={
                "location": ctx.location,
                "site_city": ctx.city,
                "tag": "",
                "type": "router",
                "host_networks": ",".join(self.host_networks),
                "os": inventory_os,
            },
            macros=macros,
            tag_prefix=ctx.tag,
            ip=ctx.ip_pool.next_public_ip(),
            template_ids=[tmpl_id] if tmpl_id else [],
        )
        return [hostid]
