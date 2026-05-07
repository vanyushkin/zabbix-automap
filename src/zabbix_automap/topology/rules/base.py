"""TopologyRule Protocol — plugin interface for topology mutations."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import BaseModel

from zabbix_automap.contracts import EnrichedHost
from zabbix_automap.topology.context import TopologyContext


@runtime_checkable
class TopologyRule(Protocol):
    """A topology rule: detects patterns in EnrichedHosts and mutates the tree.

    Rules are dispatched by TopologyEngine in priority order (lower runs first).
    Each rule has a unique stable name (used for provenance and config) and a
    pydantic Params model defining its YAML-configurable knobs.
    """

    name: str
    priority: int
    description: str

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        """Quick check: should this rule run at all given the current dataset?"""
        ...

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        """Mutate ctx via its high-level API. Active-rule recording is
        handled by the engine (it wraps execute() in `with ctx.rule(self.name)`).
        """
        ...
