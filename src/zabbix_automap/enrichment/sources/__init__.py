"""MetadataSource registry — separate from MonitoringSource registry."""

from zabbix_automap.enrichment.sources.base import MetadataSource

METADATA_SOURCES: dict[str, type[MetadataSource]] = {}

__all__ = ["MetadataSource", "METADATA_SOURCES"]
