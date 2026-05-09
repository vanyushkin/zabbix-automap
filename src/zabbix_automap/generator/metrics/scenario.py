"""Per-host trouble scenarios that drive synthetic metric value selection."""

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
    """One host's current trouble (or healthy) state plus an affected-resource index."""

    type: ScenarioType
    affected_index: int  # 0-based index into the affected resource list


class ScenarioEngine:
    """Deterministically maps (seed, hostname, os) to a per-host Scenario."""

    def __init__(self, seed: int) -> None:
        if not 0 <= seed <= 100:
            raise ValueError(f"seed must be 0–100, got {seed}")
        self._seed = seed
        self._chaos = seed / 100.0

    @property
    def seed(self) -> int:
        """Configured chaos seed (0-100)."""
        return self._seed

    def scenario_for(self, hostname: str, os_type: OsType = "linux") -> Scenario:
        """Return the per-host scenario for this engine seed."""
        rng = random.Random(self._seed + _stable_hash(hostname))
        if rng.random() >= self._chaos:
            return Scenario(type="healthy", affected_index=0)
        troubled = _TROUBLED_BY_OS[os_type]
        stype: ScenarioType = rng.choice(troubled)
        return Scenario(type=stype, affected_index=rng.randint(0, 2))
