"""Macro metadata source — reads from RawHostFacts.macros."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from zabbix_automap.contracts import RawHostFacts, ResolvedField


@dataclass(frozen=True)
class MacroConfig:
    """Schema for the macro source: target macro name and optional CSV split."""

    macro: str
    format: Literal["str", "csv"] = "str"
    default_confidence: float = 0.8


class MacroSource:
    """Resolve a field from a host's user macros."""

    type_name: str = "macro"

    def __init__(self, config: MacroConfig) -> None:
        self._config = config
        self.default_confidence = config.default_confidence

    def resolve(self, host: RawHostFacts) -> ResolvedField[object] | None:
        """Return the macro value (split on commas if format=csv), else None when absent."""
        raw = host.macros.get(self._config.macro)
        if raw is None:
            return None
        value: object = (
            [v.strip() for v in raw.split(",") if v.strip()]
            if self._config.format == "csv"
            else raw
        )
        return ResolvedField(
            value=value,
            source=f"macro.{self._config.macro}",
            confidence=self.default_confidence,
        )
