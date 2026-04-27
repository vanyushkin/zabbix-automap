from dataclasses import dataclass
from typing import Protocol

from zabbix_automap.generator.factory import ZabbixFactory
from zabbix_automap.generator.metadata import HostMetadataGenerator
from zabbix_automap.generator.topology.ip_pool import IpPool


@dataclass
class GenerateContext:
    factory: ZabbixFactory
    location: str
    city: str
    ip_pool: IpPool
    tag: str
    gen: HostMetadataGenerator


class TopologyBlock(Protocol):
    def generate(self, ctx: GenerateContext) -> list[str]:
        """Generate hosts for one city block. Returns created hostids."""
