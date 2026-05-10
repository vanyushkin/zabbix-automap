"""Pydantic schema for TopologySpec — declarative topology config.

The topology spec describes:
- A list of clients (each with their own cities + blocks)
- A list of shared cities (infra not assigned to a single client)

This is consumed by:
- TopologyGenerator (Task 5.6) — walks the spec and dispatches to PrimitiveFactories
- TopologyEngine (optionally) — uses spec to scope rules in declarative mode
"""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

from zabbix_automap.contracts import RouterPrimitive, TopologyPrimitiveUnion


class CitySpec(BaseModel):
    """A city container holding one or more topology primitives."""

    location: str
    city: str
    blocks: list[TopologyPrimitiveUnion] = Field(default_factory=list)


class ClientSpec(BaseModel):
    """A client (tenant) with their assigned cities."""

    name: str
    cities: list[CitySpec] = Field(default_factory=list)


class TopologySpec(BaseModel):
    """Top-level declarative description of an infrastructure.

    Generator: this drives host creation in monitoring.
    Builder (optional): this can scope rules to declared primitive instances.
    """

    clients: list[ClientSpec] = Field(default_factory=list)
    shared: list[CitySpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _peer_cities_have_index_zero_router(self) -> TopologySpec:
        """Every peer-city referenced by a RouterPrimitive must own a router(index=0).

        RouterFactory builds peer macros (``{$AUTOMAP_PEER}`` etc.) under the
        convention "the city's primary router is index 0", so a peer reference
        to a city without such a router silently produces a broken macro that
        only surfaces deep in rendering. Catch it at config-load time instead.
        """
        cities_with_index_zero_router: set[str] = set()
        for city in self._all_cities():
            for block in city.blocks:
                if isinstance(block, RouterPrimitive) and block.index == 0:
                    cities_with_index_zero_router.add(city.city)
                    break

        broken: list[tuple[str, str]] = []  # (referencing_city, missing_peer)
        for city in self._all_cities():
            for block in city.blocks:
                if not isinstance(block, RouterPrimitive):
                    continue
                for peer in block.peer_cities:
                    if peer not in cities_with_index_zero_router:
                        broken.append((city.city, peer))

        if broken:
            details = "; ".join(f"{ref!r} → {peer!r}" for ref, peer in broken)
            raise ValueError(
                "topology_spec: peer city must contain a RouterPrimitive with "
                f"index=0; missing: {details}"
            )
        return self

    def _all_cities(self) -> list[CitySpec]:
        cities: list[CitySpec] = list(self.shared)
        for client in self.clients:
            cities.extend(client.cities)
        return cities
