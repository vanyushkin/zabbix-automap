from zabbix_automap.builder.strategies.base import GroupingStrategy
from zabbix_automap.config.schema import GroupingConfig
from zabbix_automap.models import RawHost


class HostGroupStrategy(GroupingStrategy):
    def __init__(self, config: GroupingConfig) -> None:
        self._fallback = config.fallback_label

    def get_path(self, host: RawHost) -> list[str]:
        for group in host.groups:
            if "/" in group:
                return group.split("/")
        if host.groups:
            return [host.groups[0]]
        return [self._fallback]
