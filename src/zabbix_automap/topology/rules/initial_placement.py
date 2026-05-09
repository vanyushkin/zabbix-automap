"""initial_placement — the first rule in the topology pipeline.

Walks each EnrichedHost through the configured grouping path, creating
containers and placing the host node. Replaces the initial pass of the old
build_tree() function (lines ~106-145 of builder/graph.py).
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    NodeMetadata,
    NodeType,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params

# Allowed semantic field names that can appear in grouping_field_path.
# These match the typed fields on EnrichedHost. Module-level so other rules
# can import it later if needed. extras.* namespaced fields are not validated
# here — that can be a future extension.
_KNOWN_GROUPING_FIELDS: set[str] = {
    "location",
    "city",
    "role",
    "segment",
}


class InitialPlacementParams(BaseModel):
    """YAML-configurable knobs for the initial_placement rule."""

    grouping_field_path: list[str] = Field(default_factory=lambda: ["location", "city", "role"])
    fallback_label: str = "Unknown"
    fallback_to_parent_fields: list[str] = Field(default_factory=list)
    gateway_roles: list[str] = Field(default_factory=lambda: ["router"])
    flatten_role_containers: list[str] = Field(default_factory=lambda: ["router"])

    @field_validator("grouping_field_path", "fallback_to_parent_fields")
    @classmethod
    def _validate_field_names(cls, v: list[str]) -> list[str]:
        bad = [f for f in v if f not in _KNOWN_GROUPING_FIELDS]
        if bad:
            raise ValueError(
                f"Unknown EnrichedHost field(s) in path: {bad}. "
                f"Valid fields: {sorted(_KNOWN_GROUPING_FIELDS)}"
            )
        return v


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
        """Return True if any host matches this rule's predicate."""
        return len(hosts) > 0

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        """Build nested containers per the grouping path and add each host at the deepest one."""
        cfg = coerce_params(params, InitialPlacementParams, self.name)

        gateway_roles = set(cfg.gateway_roles)
        fallback_skip = set(cfg.fallback_to_parent_fields)
        flatten_set = set(cfg.flatten_role_containers)

        for host in ctx.hosts:
            host_role = _level_value(host, "role")
            container_id = ctx.tree.root.id
            for field_name in cfg.grouping_field_path:
                if field_name == "role" and host_role in flatten_set:
                    continue
                value = _level_value(host, field_name)
                if value is None:
                    if field_name in fallback_skip:
                        continue
                    value = cfg.fallback_label
                container = ctx.ensure_container(container_id, value, kind=field_name)
                container_id = container.id

            is_gateway = host_role in gateway_roles
            node_type = NodeType.GATEWAY if is_gateway else NodeType.HOST
            metadata = NodeMetadata(
                host=host,
                geometry_hint="right" if is_gateway else None,
            )
            node = HierarchyNode(
                id=f"host:{host.raw.host_id}",
                label=_host_label(host),
                node_type=node_type,
                metadata=metadata,
            )
            ctx.add_node(node, container_id)
