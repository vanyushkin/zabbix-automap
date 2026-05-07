"""MapRenderer adapter registry."""

from zabbix_automap.renderers.base import MapRenderer
from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

RENDERERS: dict[str, type[MapRenderer]] = {
    "zabbix_sysmap": ZabbixSysmapRenderer,
}

__all__ = ["MapRenderer", "RENDERERS"]
