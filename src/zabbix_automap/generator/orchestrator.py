"""TopologyGenerator — walks a TopologySpec and dispatches to PrimitiveFactories.

Replaces ``generator/presets/topology.py:TopologyBuilder`` (the legacy orchestrator
that walked ``generator.topology`` config and dispatched to legacy blocks).

Behavior: walks a :class:`TopologySpec`, builds a per-(client, city) :class:`GeneratorContext`,
then dispatches every block to its corresponding factory via the FACTORIES registry.
Returns the aggregated list of :class:`CreatedHost` so callers can collect all
host descriptors created across the entire spec.

Key design choices:

* The ``factories`` constructor parameter defaults to ``None``. When ``None``, the
  global :data:`FACTORIES` registry is used. This keeps tests isolated from the
  global registry — they can inject custom factories without monkey-patching.
* Unknown primitive types raise :class:`ValueError` (loud failure on misconfiguration).
"""

from __future__ import annotations

import itertools

from zabbix_automap.config.topology_spec import CitySpec, TopologySpec
from zabbix_automap.generator.factories import FACTORIES
from zabbix_automap.generator.factories.base import (
    CreatedHost,
    GeneratorContext,
    PrimitiveFactory,
)
from zabbix_automap.generator.host_writer import MonitoringHostWriter


class TopologyGenerator:
    """Walks a :class:`TopologySpec` and dispatches each primitive to its factory."""

    def __init__(
        self,
        writer: MonitoringHostWriter,
        tag_prefix: str,
        factories: dict[str, type[PrimitiveFactory]] | None = None,
        template_ids: dict[str, str] | None = None,
    ) -> None:
        self._writer = writer
        self._tag_prefix = tag_prefix
        self._factories = factories if factories is not None else FACTORIES
        self._template_ids = template_ids or {}

    def generate(self, spec: TopologySpec) -> list[CreatedHost]:
        """Dispatch every block in ``spec`` to its factory.

        Iterates clients first (with their cities) then shared cities. Returns
        the aggregated :class:`CreatedHost` list across all factories.

        A fresh ``group_index`` counter is created per ``generate()`` call and
        threaded through every per-city :class:`GeneratorContext`, so server
        groups across cities never collide in the CGN pool yet two back-to-back
        runs on the same spec produce byte-identical hosts.
        """
        group_counter = itertools.count()
        results: list[CreatedHost] = []
        for client_spec in spec.clients:
            for city in client_spec.cities:
                results.extend(
                    self._generate_city(city, client=client_spec.name, counter=group_counter)
                )
        for city in spec.shared:
            results.extend(self._generate_city(city, client=None, counter=group_counter))
        return results

    def _generate_city(
        self,
        city: CitySpec,
        client: str | None,
        counter: itertools.count[int],
    ) -> list[CreatedHost]:
        ctx = GeneratorContext(
            writer=self._writer,
            location=city.location,
            city=city.city,
            client=client,
            tag_prefix=self._tag_prefix,
            template_ids=self._template_ids,
            next_group_index=counter.__next__,
        )
        results: list[CreatedHost] = []
        for primitive in city.blocks:
            factory_cls = self._factories.get(primitive.type)
            if factory_cls is None:
                raise ValueError(
                    f"No factory registered for primitive type {primitive.type!r}; "
                    f"known types: {sorted(self._factories.keys())}"
                )
            factory = factory_cls()
            results.extend(factory.generate(ctx, primitive))
        return results
