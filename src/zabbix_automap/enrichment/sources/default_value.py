"""DefaultValue metadata source — last-resort constant fallback."""

from __future__ import annotations

from dataclasses import dataclass

from zabbix_automap.contracts import RawHostFacts, ResolvedField


@dataclass(frozen=True)
class DefaultValueConfig:
    """Schema for the default-value source: a constant fallback value plus confidence."""

    value: object
    default_confidence: float = 0.1


class DefaultValueSource:
    """Always returns a constant value; used as the last-resort fallback in a resolver chain."""

    type_name: str = "default"

    def __init__(self, config: DefaultValueConfig) -> None:
        self._config = config
        self.default_confidence = config.default_confidence

    def resolve(self, _host: RawHostFacts) -> ResolvedField[object] | None:
        """Return the configured constant as a ResolvedField, regardless of host facts."""
        # _host intentionally unused: default-value source is host-independent.
        return ResolvedField(
            value=self._config.value,
            source="default",
            confidence=self.default_confidence,
        )
