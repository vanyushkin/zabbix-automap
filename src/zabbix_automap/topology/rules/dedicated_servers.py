"""dedicated_servers — group multi-server (city, role) sets into a container.

Reads the ``automap.primitive=server`` tag set by ``ServerGroupFactory`` and
collects hosts by ``(city, role)``. When a group has 2+ members, creates a
``dedicated:<city>:<role>`` container with ``NodeMetadata(kind=
'dedicated_servers')`` and reparents every member host into it. Single
servers are left at city level (no container, by design).
"""

from __future__ import annotations

from pydantic import BaseModel

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    NodeMetadata,
    NodeType,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class DedicatedServersParams(BaseModel):
    """YAML-configurable knobs."""

    primitive_tag_key: str = "automap.primitive"
    primitive_tag_value: str = "server"


def _is_server(host: EnrichedHost, cfg: DedicatedServersParams) -> bool:
    return cfg.primitive_tag_value in host.raw.tags.get(cfg.primitive_tag_key, [])


def _group_servers(
    hosts: list[EnrichedHost], cfg: DedicatedServersParams
) -> dict[tuple[str, str], list[EnrichedHost]]:
    groups: dict[tuple[str, str], list[EnrichedHost]] = {}
    for h in hosts:
        if not _is_server(h, cfg):
            continue
        if h.city is None or h.role is None:
            continue
        groups.setdefault((h.city.value, h.role.value), []).append(h)
    return groups


def _find_city_container(ctx: TopologyContext, host_node_id: str) -> HierarchyNode | None:
    cur = ctx.parent_of(host_node_id)
    while cur is not None:
        if cur.metadata.kind == "city":
            return cur
        cur = ctx.parent_of(cur.id)
    return None


class DedicatedServersRule:
    """Group hosts tagged automap.primitive=server by (city, role) when count > 1."""

    name: str = "dedicated_servers"
    priority: int = 120
    description: str = (
        "Group hosts tagged automap.primitive=server by (city, role) into "
        "a dedicated:<city>:<role> container when the group has >=2 members"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        """Return True if any host matches this rule's predicate."""
        cfg = DedicatedServersParams()
        return any(_is_server(h, cfg) for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        """Reparent each (city, role) server group of size >=2 into a dedicated container."""
        cfg = coerce_params(params, DedicatedServersParams, self.name)

        for (city, role), members in _group_servers(ctx.hosts, cfg).items():
            if len(members) < 2:
                continue
            self._reparent_group(ctx, city=city, role=role, members=members)

    @staticmethod
    def _reparent_group(
        ctx: TopologyContext,
        *,
        city: str,
        role: str,
        members: list[EnrichedHost],
    ) -> None:
        container_id = f"dedicated:{city}:{role}"
        if ctx.get_node(container_id) is None:
            first_node_id = f"host:{members[0].raw.host_id}"
            city_container = _find_city_container(ctx, first_node_id)
            if city_container is None:
                return
            ctx.add_node(
                HierarchyNode(
                    id=container_id,
                    label=f"Dedicated {role.title()}s",
                    node_type=NodeType.CONTAINER,
                    metadata=NodeMetadata(kind="dedicated_servers"),
                ),
                city_container.id,
            )
        for m in members:
            node_id = f"host:{m.raw.host_id}"
            if ctx.get_node(node_id) is None:
                continue
            parent = ctx.parent_of(node_id)
            if parent is not None and parent.id == container_id:
                continue
            ctx.move_node(node_id, container_id)
