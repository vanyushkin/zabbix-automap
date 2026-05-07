"""MetadataSource Protocol — extracts a value for a semantic field."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from zabbix_automap.contracts import RawHostFacts, ResolvedField


@runtime_checkable
class MetadataSource(Protocol):
    """Resolves a single semantic field from RawHostFacts.

    Implementations are stateless — given the same input, always produce the
    same output. They report None when they cannot determine the value.
    """

    type_name: str
    default_confidence: float

    def resolve(self, host: RawHostFacts) -> ResolvedField[object] | None:
        """Return resolved value with provenance, or None if unresolvable."""
        ...
