"""initial_placement — the first rule in the topology pipeline.

Walks each EnrichedHost through the configured grouping path, creating
containers and placing the host node. Replaces the initial pass of the old
build_tree() function (lines ~106-145 of builder/graph.py).
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    NodeMetadata,
    NodeType,
)
from zabbix_automap.topology.context import TopologyContext


class InitialPlacementParams(BaseModel):
    """YAML-configurable knobs for the initial_placement rule."""

    grouping_field_path: list[str] = Field(default_factory=lambda: ["location", "city", "role"])
    fallback_label: str = "Unknown"
    fallback_to_parent_fields: list[str] = Field(default_factory=list)
    gateway_roles: list[str] = Field(default_factory=lambda: ["router"])


def _level_value(host: EnrichedHost, field: str) -> str | None:
    """Read a semantic field by name. Returns the string value or None."""
    rf = getattr(host, field, None)
    if rf is None:
        return None
    val = rf.value
    if not val:
        return None
    return str(val)


def _host_label(host: EnrichedHost) -> str:
    main_iface = next((i for i in host.raw.interfaces if i.is_main), None)
    if main_iface and main_iface.ip:
        return f"{host.raw.display_name}\n{main_iface.ip}"
    return host.raw.display_name


class InitialPlacementRule:
    """Place every EnrichedHost in nested containers per the grouping path."""

    name: str = "initial_placement"
    priority: int = 0
    description: str = "Place hosts in containers per the grouping config"

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        return len(hosts) > 0

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        if not isinstance(params, InitialPlacementParams):
            raise TypeError(
                f"initial_placement expected InitialPlacementParams, got {type(params).__name__}"
            )

        gateway_roles = set(params.gateway_roles)
        fallback_skip = set(params.fallback_to_parent_fields)

        for host in ctx.hosts:
            container_id = ctx.tree.root.id
            for field_name in params.grouping_field_path:
                value = _level_value(host, field_name)
                if value is None:
                    if field_name in fallback_skip:
                        continue
                    value = params.fallback_label
                container = ctx.ensure_container(container_id, value)
                container_id = container.id

            role_value = _level_value(host, "role")
            node_type = NodeType.GATEWAY if role_value in gateway_roles else NodeType.HOST
            node = HierarchyNode(
                id=f"host:{host.raw.host_id}",
                label=_host_label(host),
                node_type=node_type,
                metadata=NodeMetadata(host=host),
            )
            ctx.add_node(node, container_id)
