"""Peer resolution — specialized multi-source resolver for router peers."""

from __future__ import annotations

from dataclasses import dataclass, field

from zabbix_automap.contracts import RawHostFacts, ResolvedField


@dataclass(frozen=True)
class PeerResolverConfig:
    macro_patterns: list[str] = field(
        default_factory=lambda: [
            "{$AUTOMAP_PEER}",
            "{$AUTOMAP_PEER_2}",
            "{$AUTOMAP_PEER_3}",
            "{$AUTOMAP_PEER_4}",
            "{$AUTOMAP_PEER_5}",
        ]
    )
    inventory_field: str | None = None  # e.g., "notes" — CSV format


class PeerResolver:
    def __init__(self, config: PeerResolverConfig) -> None:
        self._config = config

    def resolve(self, host: RawHostFacts) -> list[ResolvedField[str]]:
        result: list[ResolvedField[str]] = []
        for macro_name in self._config.macro_patterns:
            value = host.macros.get(macro_name)
            if value:
                result.append(
                    ResolvedField(
                        value=value, source=f"macro.{macro_name}", confidence=0.9
                    )
                )
        if self._config.inventory_field:
            inv_value = host.inventory.get(self._config.inventory_field, "")
            if inv_value:
                for v in (s.strip() for s in inv_value.split(",")):
                    if v:
                        result.append(
                            ResolvedField(
                                value=v,
                                source=f"inventory.{self._config.inventory_field}",
                                confidence=0.7,
                            )
                        )
        return result
