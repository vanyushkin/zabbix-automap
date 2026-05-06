from __future__ import annotations

import random
from typing import Literal


class HostMetadataGenerator:
    def __init__(self, seed: int | None = None) -> None:
        self._seed = seed

    @property
    def seed(self) -> int | None:
        return self._seed

    def os_type(self, hostname: str) -> Literal["linux", "windows"]:
        """Return deterministic OS type for hostname. ~70% linux, 30% windows."""
        rng = random.Random((self._seed or 0) + sum(ord(c) for c in hostname))
        return "linux" if rng.random() < 0.7 else "windows"
