"""PrimitiveFactory Protocol — generator-side counterpart to TopologyRule.

Each factory consumes a TopologyPrimitive (RouterPrimitive, HypervisorCluster
Primitive, ServerGroupPrimitive) and creates corresponding hosts in the
monitoring system. Factories tag hosts with `automap.primitive=<type>` so
Phase 4 builder rules can identify the primitive shape later (round-trip
parity per the spec — Tasks 5.3-5.5 implement the concrete factories).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from zabbix_automap.contracts import TopologyPrimitive
from zabbix_automap.generator.host_writer import MonitoringHostWriter


@dataclass(frozen=True)
class CreatedHost:
    """Result of creating one host in the monitoring system."""

    host_id: str
    technical_name: str


@dataclass
class GeneratorContext:
    """Per-city/per-block context handed to factories."""

    writer: MonitoringHostWriter
    location: str
    city: str
    client: str | None  # None for shared/unclaimed infra
    tag_prefix: str
    # OS-type -> template id for the synthetic monitoring template that
    # ships triggers (Linux, Windows, MikroTik SNMP). Empty by default so
    # callers that don't care about triggers (round-trip tests, doc
    # examples) keep working unchanged.
    template_ids: dict[str, str] = field(default_factory=dict)
    _next_host_id: int = 0

    def next_host_id(self) -> str:
        """Generate a unique host id for tests (sequence-based)."""
        self._next_host_id += 1
        return str(self._next_host_id)

    def template_ids_for(self, os_type: str) -> list[str]:
        """Return the matching template id list for ``os_type``, or empty."""
        tid = self.template_ids.get(os_type)
        return [tid] if tid else []


@runtime_checkable
class PrimitiveFactory(Protocol):
    """Generator side: turn a TopologyPrimitive into hosts in the monitoring system."""

    primitive_type: type[TopologyPrimitive]

    def generate(self, ctx: GeneratorContext, primitive: TopologyPrimitive) -> list[CreatedHost]:
        """Create hosts in monitoring matching the primitive. Return list of
        created host descriptors so the orchestrator can collect them all."""
