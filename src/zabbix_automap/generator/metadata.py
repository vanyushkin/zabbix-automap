from __future__ import annotations

import random
from typing import Any, Literal

from faker import Faker


class HostMetadataGenerator:
    def __init__(self, seed: int | None = None) -> None:
        self._faker = Faker()
        self._seed = seed

    @property
    def seed(self) -> int | None:
        return self._seed

    def os_type(self, hostname: str) -> Literal["linux", "windows"]:
        """Return deterministic OS type for hostname. ~70% linux, 30% windows."""
        rng = random.Random((self._seed or 0) + sum(ord(c) for c in hostname))
        return "linux" if rng.random() < 0.7 else "windows"

    def generate(
        self,
        index: int,
        location: str,
        city: str,
        segment: str,
        is_gateway: bool,
    ) -> dict[str, Any]:
        # Re-seed before each call so the same (seed, index) pair always produces
        # the same output, regardless of how many other generators exist.
        if self._seed is not None:
            Faker.seed(self._seed + index)
        if is_gateway:
            hostname = f"router-{city.lower()[:3]}-{index:02d}"
            visible_name = f"Router {city} {index:02d}"
            device_type = "router"
        else:
            hostname = f"host-{self._faker.lexify('???')}-{index:02d}"
            visible_name = f"{self._faker.last_name()} Server {index:02d}"
            device_type = self._faker.random_element(["server", "vm", "appliance"])

        os_name, os_short = self._faker.random_element(
            [
                ("Linux", "Linux"),
                ("Windows", "Windows"),
                ("FreeBSD", "FreeBSD"),
            ]
        )

        return {
            "hostname": hostname,
            "visible_name": visible_name,
            "inventory": {
                "location": location,
                "site_city": city,
                "tag": segment,
                "type": device_type,
                "os": os_name,
                "os_short": os_short,
                "notes": "",
            },
            "groups": ["Routers" if is_gateway else "Servers"],
            "macros": {},
        }
