"""YamlOverride metadata source — explicit per-host overrides from local YAML."""

from __future__ import annotations

from dataclasses import dataclass, field

from zabbix_automap.contracts import RawHostFacts, ResolvedField


@dataclass(frozen=True)
class YamlOverrideConfig:
    """Schema for the yaml-override source: an explicit technical_name -> value map."""

    overrides: dict[str, object] = field(default_factory=dict)
    default_confidence: float = 1.0


class YamlOverrideSource:
    """Resolve a field from explicit per-host overrides keyed by technical_name."""

    type_name: str = "yaml_override"

    def __init__(self, config: YamlOverrideConfig) -> None:
        self._config = config
        self.default_confidence = config.default_confidence

    def resolve(self, host: RawHostFacts) -> ResolvedField[object] | None:
        """Return the override value for this host if one is configured, else None."""
        if host.technical_name not in self._config.overrides:
            return None
        return ResolvedField(
            value=self._config.overrides[host.technical_name],
            source="yaml_override",
            confidence=self.default_confidence,
        )
