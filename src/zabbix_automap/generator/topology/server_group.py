from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from zabbix_automap.generator.topology.ip_pool import IpPool

if TYPE_CHECKING:
    from zabbix_automap.generator.factory import ZabbixFactory
    from zabbix_automap.generator.metadata import HostMetadataGenerator


@dataclass
class ServerGroup:
    count: int = 3

    def generate(
        self,
        factory: ZabbixFactory,
        location: str,
        city: str,
        ip_pool: IpPool,
        tag: str,
        gen: HostMetadataGenerator,
    ) -> list[str]:
        server_group_id = factory.ensure_group("Servers")
        city_prefix = city.lower()[:3]
        subnet = ip_pool.next_private_subnet()
        hostids: list[str] = []
        for i in range(self.count):
            hostid = factory.create_host(
                hostname=f"srv-{city_prefix}-{i:02d}",
                visible_name=f"Server {city} {i:02d}",
                group_ids=[server_group_id],
                inventory={
                    "location": location,
                    "site_city": city,
                    "tag": "",
                    "type": "server",
                    "host_networks": "",
                },
                macros={},
                tag_prefix=tag,
                ip=ip_pool.next_private_ip(subnet),
            )
            hostids.append(hostid)
        return hostids
