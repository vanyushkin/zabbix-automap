"""EnrichmentPipeline — orchestrates FieldResolvers per semantic field."""

from __future__ import annotations

from dataclasses import dataclass, field

from zabbix_automap.contracts import EnrichedHost, RawHostFacts, ResolvedField
from zabbix_automap.enrichment.peers import PeerResolver
from zabbix_automap.enrichment.resolver import FieldResolver


@dataclass
class EnrichmentPipeline:
    """Wires FieldResolvers per known semantic field, plus peer resolution
    and a flexible extras map for plugin-defined fields."""

    location_resolver: FieldResolver | None
    city_resolver: FieldResolver | None
    role_resolver: FieldResolver | None
    segment_resolver: FieldResolver | None
    clients_resolver: FieldResolver  # MUST be present (multi=True)
    networks_resolver: FieldResolver | None
    peer_resolver: PeerResolver
    extras_resolvers: dict[str, FieldResolver] = field(default_factory=dict)

    def enrich(self, raw_hosts: list[RawHostFacts]) -> list[EnrichedHost]:
        return [self._enrich_one(h) for h in raw_hosts]

    def _enrich_one(self, raw: RawHostFacts) -> EnrichedHost:
        clients_field = self.clients_resolver.resolve(raw)
        clients_typed: ResolvedField[frozenset[str]] = (
            self._coerce_to_frozenset(clients_field)
            if clients_field is not None
            else ResolvedField(value=frozenset(), source="default", confidence=0.0)
        )

        networks_field = (
            self.networks_resolver.resolve(raw) if self.networks_resolver else None
        )
        networks_typed: ResolvedField[list[str]] = (
            self._coerce_to_strlist(networks_field)
            if networks_field is not None
            else ResolvedField(value=[], source="default", confidence=0.0)
        )

        return EnrichedHost(
            raw=raw,
            location=self._coerce_to_str(
                self.location_resolver.resolve(raw) if self.location_resolver else None
            ),
            city=self._coerce_to_str(
                self.city_resolver.resolve(raw) if self.city_resolver else None
            ),
            role=self._coerce_to_str(
                self.role_resolver.resolve(raw) if self.role_resolver else None
            ),
            segment=self._coerce_to_str(
                self.segment_resolver.resolve(raw) if self.segment_resolver else None
            ),
            clients=clients_typed,
            networks=networks_typed,
            peers=self.peer_resolver.resolve(raw),
            extras={
                k: r
                for k, resolver in self.extras_resolvers.items()
                for r in [resolver.resolve(raw)]
                if r is not None
            },
        )

    @staticmethod
    def _coerce_to_str(rf: ResolvedField[object] | None) -> ResolvedField[str] | None:
        if rf is None:
            return None
        if not isinstance(rf.value, str):
            return None
        return ResolvedField(
            value=rf.value, source=rf.source, confidence=rf.confidence, detail=rf.detail
        )

    @staticmethod
    def _coerce_to_frozenset(
        rf: ResolvedField[object],
    ) -> ResolvedField[frozenset[str]]:
        if isinstance(rf.value, frozenset):
            typed: frozenset[str] = frozenset(str(v) for v in rf.value)
            return ResolvedField(
                value=typed, source=rf.source, confidence=rf.confidence, detail=rf.detail
            )
        return ResolvedField(value=frozenset(), source=rf.source, confidence=0.0)

    @staticmethod
    def _coerce_to_strlist(rf: ResolvedField[object]) -> ResolvedField[list[str]]:
        if isinstance(rf.value, list):
            return ResolvedField(
                value=[str(x) for x in rf.value],
                source=rf.source,
                confidence=rf.confidence,
                detail=rf.detail,
            )
        return ResolvedField(value=[], source=rf.source, confidence=0.0)
