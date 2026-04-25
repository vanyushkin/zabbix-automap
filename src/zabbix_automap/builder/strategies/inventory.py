from zabbix_automap.builder.strategies.base import GroupingStrategy
from zabbix_automap.config.schema import GroupingConfig
from zabbix_automap.models import RawHost


class InventoryStrategy(GroupingStrategy):
    def __init__(self, config: GroupingConfig) -> None:
        self._fields = [level.inventory_field for level in config.levels]
        self._fallback = config.fallback_label

    def get_path(self, host: RawHost) -> list[str]:
        return [host.inventory.get(f) or self._fallback for f in self._fields]
