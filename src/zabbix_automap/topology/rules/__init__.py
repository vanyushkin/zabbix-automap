"""Topology rules registry. Built-in rules will register themselves here in
Tasks 4.4-4.11. Custom rules are added via the same dict."""

from zabbix_automap.topology.rules.base import TopologyRule

RULES: dict[str, type[TopologyRule]] = {}

__all__ = ["TopologyRule", "RULES"]
