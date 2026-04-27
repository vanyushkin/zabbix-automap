from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from zabbix_automap.generator.topology.ip_pool import IpPool

if TYPE_CHECKING:
    from zabbix_automap.generator.factory import ZabbixFactory
    from zabbix_automap.generator.metadata import HostMetadataGenerator


@dataclass
class RouterNode:
    peer_name: str | None = None

    def generate(
        self,
        factory: ZabbixFactory,
        location: str,
        city: str,
        ip_pool: IpPool,
        tag: str,
        gen: HostMetadataGenerator,
    ) -> list[str]:
        router_group_id = factory.ensure_group("Routers")
        hostname = f"router-{city.lower()[:3]}-00"
        macros: dict[str, str] = {}
        if self.peer_name:
            macros["{$AUTOMAP_PEER}"] = self.peer_name
        hostid = factory.create_host(
            hostname=hostname,
            visible_name=f"Router {city}",
            group_ids=[router_group_id],
            inventory={
                "location": location,
                "site_city": city,
                "tag": "",
                "type": "router",
                "host_networks": "",
            },
            macros=macros,
            tag_prefix=tag,
            ip=ip_pool.next_public_ip(),
        )
        return [hostid]
