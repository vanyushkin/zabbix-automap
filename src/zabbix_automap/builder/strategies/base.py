from abc import ABC, abstractmethod

from zabbix_automap.models import RawHost


class GroupingStrategy(ABC):
    @abstractmethod
    def get_path(self, host: RawHost) -> list[str]:
        """Return hierarchy path, e.g. ['Russia', 'Moscow', 'VLAN100']."""
        ...
