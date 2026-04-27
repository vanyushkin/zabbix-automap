from zabbix_automap.builder.strategies.base import GroupingStrategy
from zabbix_automap.config.schema import GroupingConfig
from zabbix_automap.models import RawHost


class InventoryStrategy(GroupingStrategy):
    def __init__(self, config: GroupingConfig) -> None:
        self._levels = config.levels
        self._fallback = config.fallback_label

    def get_path(self, host: RawHost) -> list[str]:
        path: list[str] = []
        for level in self._levels:
            value = host.inventory.get(level.inventory_field) or ""
            if not value and level.fallback_to_parent:
                continue  # skip level: host lands in parent container
            path.append(value if value else self._fallback)
        return path
