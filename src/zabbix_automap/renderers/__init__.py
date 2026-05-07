"""MapRenderer adapter registry."""

from zabbix_automap.renderers.base import MapRenderer

RENDERERS: dict[str, type[MapRenderer]] = {}

__all__ = ["MapRenderer", "RENDERERS"]
