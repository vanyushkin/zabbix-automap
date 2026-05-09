"""Layout-search package — Protocol + concrete strategy registry."""

from __future__ import annotations

from zabbix_automap.layout.search.base import LayoutSearchStrategy, Scope
from zabbix_automap.layout.search.no_search import NoSearchStrategy
from zabbix_automap.layout.search.smart import SmartSearchStrategy
from zabbix_automap.layout.search.staged import StagedSearchStrategy

SEARCHES: dict[str, type[LayoutSearchStrategy]] = {
    "off": NoSearchStrategy,
    "staged": StagedSearchStrategy,
    "smart": SmartSearchStrategy,
}

__all__ = [
    "SEARCHES",
    "LayoutSearchStrategy",
    "NoSearchStrategy",
    "Scope",
    "SmartSearchStrategy",
    "StagedSearchStrategy",
]
