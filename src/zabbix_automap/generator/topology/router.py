from __future__ import annotations

from dataclasses import dataclass, field

from zabbix_automap.generator.topology.base import GenerateContext


@dataclass
class RouterNode:
    peer_names: list[str] = field(default_factory=list)
    index: int = 0

    def generate(self, ctx: GenerateContext) -> list[str]:
        router_group_id = ctx.factory.ensure_group("Routers")
        city_prefix = ctx.city.lower()[:3]
        hostname = f"router-{city_prefix}-{self.index:02d}"
        os = ctx.gen.os_type(hostname)
        tmpl_id = ctx.template_ids.get(os)
        macros: dict[str, str] = {}
        for i, name in enumerate(self.peer_names):
            key = "{$AUTOMAP_PEER}" if i == 0 else f"{{$AUTOMAP_PEER_{i + 1}}}"
            macros[key] = name
        visible = (
            f"Router {ctx.city}"
            if self.index == 0
            else f"Router {ctx.city} {self.index:02d}"
        )
        hostid = ctx.factory.create_host(
            hostname=hostname,
            visible_name=visible,
            group_ids=[router_group_id],
            inventory={
                "location": ctx.location,
                "site_city": ctx.city,
                "tag": "",
                "type": "router",
                "host_networks": "",
                "os": "Linux" if os == "linux" else "Windows",
            },
            macros=macros,
            tag_prefix=ctx.tag,
            ip=ctx.ip_pool.next_public_ip(),
            template_ids=[tmpl_id] if tmpl_id else [],
        )
        return [hostid]
