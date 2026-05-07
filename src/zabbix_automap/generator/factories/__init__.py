"""PrimitiveFactory registry. Per-primitive factories register here.

Mirrors the topology rules registry pattern from Phase 4.
"""

from zabbix_automap.generator.factories.base import (
    CreatedHost,
    GeneratorContext,
    PrimitiveFactory,
)
from zabbix_automap.generator.factories.router import RouterFactory

FACTORIES: dict[str, type[PrimitiveFactory]] = {
    "router": RouterFactory,
}

__all__ = [
    "PrimitiveFactory",
    "GeneratorContext",
    "CreatedHost",
    "FACTORIES",
    "RouterFactory",
]
