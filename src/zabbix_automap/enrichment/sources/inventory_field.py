"""InventoryField metadata source — reads from RawHostFacts.inventory."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from zabbix_automap.contracts import RawHostFacts, ResolvedField


@dataclass(frozen=True)
class InventoryFieldConfig:
    field: str
    format: Literal["str", "csv"] = "str"
    default_confidence: float = 0.9


class InventoryFieldSource:
    type_name: str = "inventory_field"

    def __init__(self, config: InventoryFieldConfig) -> None:
        self._config = config
        self.default_confidence = config.default_confidence

    def resolve(self, host: RawHostFacts) -> ResolvedField[object] | None:
        raw = host.inventory.get(self._config.field)
        if not raw:
            return None
        value: object
        if self._config.format == "csv":
            value = [v.strip() for v in raw.split(",") if v.strip()]
        else:
            value = raw
        return ResolvedField(
            value=value,
            source=f"inventory.{self._config.field}",
            confidence=self.default_confidence,
        )
