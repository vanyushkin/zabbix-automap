from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Literal

from zabbix_automap.generator.metrics.schema import OsType

ScenarioType = Literal[
    "healthy",
    "disk_warning",
    "disk_critical",
    "net_saturated",
    "service_down",
    "link_down",
    "host_down",
]

_TROUBLED_BY_OS: dict[str, list[ScenarioType]] = {
    "linux": ["disk_warning", "disk_critical", "net_saturated", "service_down", "host_down"],
    "windows": ["disk_warning", "disk_critical", "net_saturated", "service_down", "host_down"],
    "snmp": ["net_saturated", "link_down", "host_down"],
}


def _stable_hash(s: str) -> int:
    return sum(ord(c) for c in s)


@dataclass(frozen=True)
class Scenario:
    type: ScenarioType
    affected_index: int  # 0-based index into the affected resource list


class ScenarioEngine:
    def __init__(self, seed: int) -> None:
        if not 0 <= seed <= 100:
            raise ValueError(f"seed must be 0–100, got {seed}")
        self._seed = seed
        self._chaos = seed / 100.0

    @property
    def seed(self) -> int:
        return self._seed

    def scenario_for(self, hostname: str, os_type: OsType = "linux") -> Scenario:
        rng = random.Random(self._seed + _stable_hash(hostname))
        if rng.random() >= self._chaos:
            return Scenario(type="healthy", affected_index=0)
        troubled = _TROUBLED_BY_OS[os_type]
        stype: ScenarioType = rng.choice(troubled)
        return Scenario(type=stype, affected_index=rng.randint(0, 2))
