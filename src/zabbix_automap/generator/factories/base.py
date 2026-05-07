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


@dataclass(frozen=True)
class CreatedHost:
    """Result of creating one host in the monitoring system."""

    host_id: str
    technical_name: str


@dataclass
class GeneratorContext:
    """Per-city/per-block context handed to factories.

    The `writer` is intentionally typed as `object` here to avoid a circular
    import with `host_writer.py`. Factories will construct it as a Protocol-
    typed reference (`MonitoringHostWriter`) once Task 5.2 lands the renamed
    ZabbixHostWriter.
    """

    writer: object  # MonitoringHostWriter — see Task 5.2 (avoids circular import)
    location: str
    city: str
    client: str | None  # None for shared/unclaimed infra
    tag_prefix: str
    next_host_id_seq: list[int] = field(default_factory=lambda: [0])

    def next_host_id(self) -> str:
        """Generate a unique host id for tests (sequence-based)."""
        self.next_host_id_seq[0] += 1
        return str(self.next_host_id_seq[0])


@runtime_checkable
class PrimitiveFactory(Protocol):
    """Generator side: turn a TopologyPrimitive into hosts in the monitoring system."""

    primitive_type: type[TopologyPrimitive]

    def generate(self, ctx: GeneratorContext, primitive: TopologyPrimitive) -> list[CreatedHost]:
        """Create hosts in monitoring matching the primitive. Return list of
        created host descriptors so the orchestrator can collect them all."""
        ...
