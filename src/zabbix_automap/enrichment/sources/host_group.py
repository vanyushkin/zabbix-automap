"""HostGroup metadata source — maps host group membership to a value."""

from __future__ import annotations

from dataclasses import dataclass, field

from zabbix_automap.contracts import RawHostFacts, ResolvedField


@dataclass(frozen=True)
class HostGroupConfig:
    """Schema for the host-group source: a group-name -> field-value map plus confidence."""

    map: dict[str, str] = field(default_factory=dict)
    default_confidence: float = 0.7


class HostGroupSource:
    """Resolve a field by mapping a host's group membership to a configured value."""

    type_name: str = "host_group"

    def __init__(self, config: HostGroupConfig) -> None:
        self._config = config
        self.default_confidence = config.default_confidence

    def resolve(self, host: RawHostFacts) -> ResolvedField[object] | None:
        """Return the mapped value of the first matching host group, else None."""
        for group in host.groups:
            if group in self._config.map:
                return ResolvedField(
                    value=self._config.map[group],
                    source=f"host_group.{group}",
                    confidence=self.default_confidence,
                )
        return None
