"""MonitoringSource adapter registry. Plugins register here."""

from zabbix_automap.sources.base import HostQuery, MonitoringSource, SourceHealth

SOURCES: dict[str, type[MonitoringSource]] = {}

__all__ = ["MonitoringSource", "HostQuery", "SourceHealth", "SOURCES"]
