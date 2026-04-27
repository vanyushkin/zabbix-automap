from dataclasses import dataclass

from zabbix_automap.generator.topology.base import GenerateContext


@dataclass
class RouterNode:
    peer_name: str | None = None

    def generate(self, ctx: GenerateContext) -> list[str]:
        router_group_id = ctx.factory.ensure_group("Routers")
        hostname = f"router-{ctx.city.lower()[:3]}-00"
        os = ctx.gen.os_type(hostname)
        tmpl_id = ctx.template_ids.get(os)
        macros: dict[str, str] = {}
        if self.peer_name:
            macros["{$AUTOMAP_PEER}"] = self.peer_name
        hostid = ctx.factory.create_host(
            hostname=hostname,
            visible_name=f"Router {ctx.city}",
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
