"""FieldResolver — runs an ordered MetadataSource list to resolve one field."""

from __future__ import annotations

from collections.abc import Iterable

from zabbix_automap.contracts import RawHostFacts, ResolvedField
from zabbix_automap.enrichment.sources.base import MetadataSource


class FieldResolver:
    """Tries sources in order, returns first non-None result.

    Set multi=True for fields like `clients` that should aggregate values
    across all sources rather than picking the first.
    """

    def __init__(self, sources: Iterable[MetadataSource], multi: bool = False) -> None:
        self._sources = list(sources)
        self._multi = multi

    def resolve(self, host: RawHostFacts) -> ResolvedField[object] | None:
        if self._multi:
            return self._resolve_multi(host)
        for source in self._sources:
            result = source.resolve(host)
            if result is not None:
                return result
        return None

    def _resolve_multi(self, host: RawHostFacts) -> ResolvedField[object] | None:
        merged: set[str] = set()
        sources_used: list[str] = []
        max_conf = 0.0
        for source in self._sources:
            result = source.resolve(host)
            if result is None:
                continue
            if isinstance(result.value, frozenset):
                merged.update(str(v) for v in result.value)
            elif isinstance(result.value, list):
                merged.update(str(v) for v in result.value)
            elif isinstance(result.value, str):
                merged.add(result.value)
            sources_used.append(result.source)
            max_conf = max(max_conf, result.confidence)
        if not merged:
            return None
        return ResolvedField(
            value=frozenset(merged),
            source=",".join(sources_used),
            confidence=max_conf,
        )
