"""PrimitiveFactory registry. Per-primitive factories register here.

Mirrors the topology rules registry pattern from Phase 4.
"""

from zabbix_automap.generator.factories.base import (
    CreatedHost,
    GeneratorContext,
    PrimitiveFactory,
)
from zabbix_automap.generator.factories.hypervisor_cluster import HypervisorClusterFactory
from zabbix_automap.generator.factories.router import RouterFactory
from zabbix_automap.generator.factories.server_group import ServerGroupFactory

FACTORIES: dict[str, type[PrimitiveFactory]] = {
    "router": RouterFactory,
    "server_group": ServerGroupFactory,
    "hypervisor_cluster": HypervisorClusterFactory,
}

__all__ = [
    "PrimitiveFactory",
    "GeneratorContext",
    "CreatedHost",
    "FACTORIES",
    "RouterFactory",
    "ServerGroupFactory",
    "HypervisorClusterFactory",
]
