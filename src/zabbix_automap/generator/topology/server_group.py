from dataclasses import dataclass

from zabbix_automap.generator.topology.base import GenerateContext


@dataclass
class ServerGroup:
    count: int = 3

    def generate(self, ctx: GenerateContext) -> list[str]:
        server_group_id = ctx.factory.ensure_group("Servers")
        city_prefix = ctx.city.lower()[:3]
        subnet = ctx.ip_pool.next_private_subnet()
        hostids: list[str] = []
        for i in range(self.count):
            hostname = f"srv-{city_prefix}-{i:02d}"
            os = ctx.gen.os_type(hostname)
            tmpl_id = ctx.template_ids.get(os)
            hostid = ctx.factory.create_host(
                hostname=hostname,
                visible_name=f"Server {ctx.city} {i:02d}",
                group_ids=[server_group_id],
                inventory={
                    "location": ctx.location,
                    "site_city": ctx.city,
                    "tag": "",
                    "type": "server",
                    "host_networks": "",
                    "os": "Linux" if os == "linux" else "Windows",
                },
                macros={},
                tag_prefix=ctx.tag,
                ip=ctx.ip_pool.next_private_ip(subnet),
                template_ids=[tmpl_id] if tmpl_id else [],
            )
            hostids.append(hostid)
        return hostids
