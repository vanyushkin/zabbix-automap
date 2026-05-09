"""Layout-search package — Protocol + concrete strategy registry."""

from __future__ import annotations

from zabbix_automap.layout.search.base import LayoutSearchStrategy, Scope
from zabbix_automap.layout.search.no_search import NoSearchStrategy

SEARCHES: dict[str, type[LayoutSearchStrategy]] = {
    "off": NoSearchStrategy,
    # "staged" and "smart" registered in later tasks
}

__all__ = ["SEARCHES", "LayoutSearchStrategy", "NoSearchStrategy", "Scope"]
