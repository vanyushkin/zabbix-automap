from abc import ABC, abstractmethod

from zabbix_automap.generator.factory import ZabbixFactory
from zabbix_automap.generator.metadata import HostMetadataGenerator


class Preset(ABC):
    def __init__(self, factory: ZabbixFactory, gen: HostMetadataGenerator) -> None:
        self._factory = factory
        self._gen = gen

    @abstractmethod
    def generate(self, host_count: int, tag_prefix: str) -> list[str]:
        """Create all hosts/groups. Returns list of created hostids."""
        ...
