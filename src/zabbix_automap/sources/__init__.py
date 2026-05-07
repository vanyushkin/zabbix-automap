"""MonitoringSource adapter registry. Plugins register here."""

from zabbix_automap.sources.base import HostQuery, MonitoringSource, SourceHealth
from zabbix_automap.sources.zabbix import ZabbixMonitoringSource

SOURCES: dict[str, type[MonitoringSource]] = {
    "zabbix": ZabbixMonitoringSource,
}

__all__ = ["MonitoringSource", "HostQuery", "SourceHealth", "SOURCES"]
