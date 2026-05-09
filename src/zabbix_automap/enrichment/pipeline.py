"""EnrichmentPipeline — orchestrates FieldResolvers per semantic field."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from zabbix_automap.contracts import EnrichedHost, RawHostFacts, ResolvedField
from zabbix_automap.enrichment.resolver import FieldResolver

logger = logging.getLogger(__name__)


@dataclass
class EnrichmentPipeline:
    """Wires FieldResolvers per known semantic field plus a flexible extras
    map for plugin-defined fields. ``peers_resolver`` is a multi=True resolver
    same as ``clients_resolver`` — peers come back as a frozenset of names.
    """

    location_resolver: FieldResolver | None
    city_resolver: FieldResolver | None
    role_resolver: FieldResolver | None
    segment_resolver: FieldResolver | None
    clients_resolver: FieldResolver  # MUST be present (multi=True)
    networks_resolver: FieldResolver | None
    peers_resolver: FieldResolver  # MUST be present (multi=True)
    extras_resolvers: dict[str, FieldResolver] = field(default_factory=dict)

    def enrich(self, raw_hosts: list[RawHostFacts]) -> list[EnrichedHost]:
        """Resolve every semantic field for each raw host into an EnrichedHost."""
        return [self._enrich_one(h) for h in raw_hosts]

    def _enrich_one(self, raw: RawHostFacts) -> EnrichedHost:
        clients_field = self.clients_resolver.resolve(raw)
        clients_typed: ResolvedField[frozenset[str]] = (
            self._coerce_to_frozenset(clients_field, host_id=raw.host_id, field_name="clients")
            if clients_field is not None
            else ResolvedField(value=frozenset(), source="default", confidence=0.0)
        )

        networks_field = self.networks_resolver.resolve(raw) if self.networks_resolver else None
        networks_typed: ResolvedField[list[str]] = (
            self._coerce_to_strlist(networks_field, host_id=raw.host_id, field_name="networks")
            if networks_field is not None
            else ResolvedField(value=[], source="default", confidence=0.0)
        )

        peers_field = self.peers_resolver.resolve(raw)
        peers_typed: ResolvedField[frozenset[str]] = (
            self._coerce_to_frozenset(peers_field, host_id=raw.host_id, field_name="peers")
            if peers_field is not None
            else ResolvedField(value=frozenset(), source="default", confidence=0.0)
        )

        return EnrichedHost(
            raw=raw,
            location=self._coerce_to_str(
                self.location_resolver.resolve(raw) if self.location_resolver else None,
                host_id=raw.host_id,
                field_name="location",
            ),
            city=self._coerce_to_str(
                self.city_resolver.resolve(raw) if self.city_resolver else None,
                host_id=raw.host_id,
                field_name="city",
            ),
            role=self._coerce_to_str(
                self.role_resolver.resolve(raw) if self.role_resolver else None,
                host_id=raw.host_id,
                field_name="role",
            ),
            segment=self._coerce_to_str(
                self.segment_resolver.resolve(raw) if self.segment_resolver else None,
                host_id=raw.host_id,
                field_name="segment",
            ),
            clients=clients_typed,
            networks=networks_typed,
            peers=peers_typed,
            extras={
                k: r
                for k, resolver in self.extras_resolvers.items()
                for r in [resolver.resolve(raw)]
                if r is not None
            },
        )

    @staticmethod
    def _coerce_to_str(
        rf: ResolvedField[object] | None,
        *,
        host_id: str,
        field_name: str,
    ) -> ResolvedField[str] | None:
        if rf is None:
            return None
        if not isinstance(rf.value, str):
            logger.warning(
                "host %s field %r expected str, got %s — returning None",
                host_id,
                field_name,
                type(rf.value).__name__,
            )
            return None
        return ResolvedField(
            value=rf.value, source=rf.source, confidence=rf.confidence, detail=rf.detail
        )

    @staticmethod
    def _coerce_to_frozenset(
        rf: ResolvedField[object],
        *,
        host_id: str,
        field_name: str,
    ) -> ResolvedField[frozenset[str]]:
        if isinstance(rf.value, frozenset):
            typed: frozenset[str] = frozenset(str(v) for v in rf.value)
            return ResolvedField(
                value=typed, source=rf.source, confidence=rf.confidence, detail=rf.detail
            )
        logger.warning(
            "host %s field %r expected frozenset, got %s — returning empty",
            host_id,
            field_name,
            type(rf.value).__name__,
        )
        return ResolvedField(value=frozenset(), source=rf.source, confidence=0.0)

    @staticmethod
    def _coerce_to_strlist(
        rf: ResolvedField[object],
        *,
        host_id: str,
        field_name: str,
    ) -> ResolvedField[list[str]]:
        if isinstance(rf.value, list):
            return ResolvedField(
                value=[str(x) for x in rf.value],
                source=rf.source,
                confidence=rf.confidence,
                detail=rf.detail,
            )
        logger.warning(
            "host %s field %r expected list, got %s — returning empty",
            host_id,
            field_name,
            type(rf.value).__name__,
        )
        return ResolvedField(value=[], source=rf.source, confidence=0.0)
