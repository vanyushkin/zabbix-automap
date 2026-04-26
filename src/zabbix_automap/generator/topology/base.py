from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from zabbix_automap.generator.factory import ZabbixFactory
    from zabbix_automap.generator.metadata import HostMetadataGenerator
    from zabbix_automap.generator.topology.ip_pool import IpPool


class TopologyBlock(Protocol):
    def generate(
        self,
        factory: "ZabbixFactory",
        location: str,
        city: str,
        ip_pool: "IpPool",
        tag: str,
        gen: "HostMetadataGenerator",
    ) -> list[str]:
        """Generate hosts for one city block. Returns created hostids."""
        ...
