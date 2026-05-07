"""PrimitiveFactory registry. Per-primitive factories register here.

Mirrors the topology rules registry pattern from Phase 4.
"""

from zabbix_automap.generator.factories.base import (
    CreatedHost,
    GeneratorContext,
    PrimitiveFactory,
)

FACTORIES: dict[str, type[PrimitiveFactory]] = {}

__all__ = ["PrimitiveFactory", "GeneratorContext", "CreatedHost", "FACTORIES"]
