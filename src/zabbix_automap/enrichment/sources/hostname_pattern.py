"""HostnamePattern metadata source — regex match on technical_name."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from zabbix_automap.contracts import RawHostFacts, ResolvedField


@dataclass(frozen=True)
class HostnamePatternConfig:
    """Schema for the hostname-pattern source: regex, named capture group, and value map."""

    pattern: str
    capture_group: str
    map: dict[str, str] = field(default_factory=dict)
    default_confidence: float = 0.4


class HostnamePatternSource:
    """Resolve a field by regex-matching the host's technical_name and remapping a named group."""

    type_name: str = "hostname_pattern"

    def __init__(self, config: HostnamePatternConfig) -> None:
        self._config = config
        self.default_confidence = config.default_confidence
        self._regex = re.compile(config.pattern)

    def resolve(self, host: RawHostFacts) -> ResolvedField[object] | None:
        """Return the mapped capture-group value if the regex matches, else None."""
        match = self._regex.match(host.technical_name)
        if match is None:
            return None
        try:
            captured = match.group(self._config.capture_group)
        except IndexError:
            return None
        if captured is None:
            return None
        value = self._config.map.get(captured, captured)
        return ResolvedField(
            value=value,
            source=f"hostname_pattern.{self._config.capture_group}",
            confidence=self.default_confidence,
        )
