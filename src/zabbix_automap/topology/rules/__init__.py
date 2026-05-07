"""Topology rules registry. Built-in rules will register themselves here in
Tasks 4.4-4.11. Custom rules are added via the same dict."""

from zabbix_automap.topology.rules.base import TopologyRule
from zabbix_automap.topology.rules.initial_placement import (
    InitialPlacementParams,
    InitialPlacementRule,
)

RULES: dict[str, type[TopologyRule]] = {
    "initial_placement": InitialPlacementRule,
}

__all__ = [
    "RULES",
    "InitialPlacementParams",
    "InitialPlacementRule",
    "TopologyRule",
]
