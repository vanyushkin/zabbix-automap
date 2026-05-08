"""DedicatedServersRule: container only when group has >1 server."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    TopologyTree,
)
from zabbix_automap.contracts.enriched import EnrichedHost, ResolvedField
from zabbix_automap.contracts.facts import RawHostFacts
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.dedicated_servers import (
    DedicatedServersParams,
    DedicatedServersRule,
)


def _server(
    host_id: str,
    role: str = "server",
    city: str = "Moscow",
    addressing: str = "public",
) -> EnrichedHost:
    raw = RawHostFacts(
        source="z",
        host_id=host_id,
        technical_name=f"srv-{host_id}",
        display_name=f"srv-{host_id}",
        interfaces=[],
        inventory={},
        tags={
            "automap.primitive": ["server"],
            "automap.addressing": [addressing],
        },
        macros={},
        groups=[],
        items=[],
    )
    return EnrichedHost(
        raw=raw,
        location=None,
        city=ResolvedField(value=city, source="x", confidence=1.0),
        role=ResolvedField(value=role, source="x", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="x", confidence=1.0),
        networks=ResolvedField(value=[], source="x", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="x", confidence=1.0),
    )


def _ctx_with_servers(hosts: list[EnrichedHost]) -> TopologyContext:
    city = HierarchyNode(
        id="city:Moscow",
        label="Moscow",
        node_type=NodeType.CONTAINER,
        metadata=NodeMetadata(kind="city"),
    )
    for h in hosts:
        city.children.append(
            HierarchyNode(
                id=f"host:{h.raw.host_id}",
                label=h.raw.display_name,
                node_type=NodeType.HOST,
                metadata=NodeMetadata(host=h),
            )
        )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[city],
    )
    return TopologyContext(hosts=hosts, tree=TopologyTree(root=root, links=[]))


def test_single_server_stays_at_city_level() -> None:
    ctx = _ctx_with_servers([_server("1")])
    DedicatedServersRule().execute(ctx, DedicatedServersParams())
    parent = ctx.parent_of("host:1")
    assert parent is not None
    assert parent.id == "city:Moscow"
    containers = [n for n in ctx.find_nodes() if n.metadata.kind == "dedicated_servers"]
    assert containers == []


def test_two_servers_get_container() -> None:
    hosts = [_server("1"), _server("2")]
    ctx = _ctx_with_servers(hosts)
    DedicatedServersRule().execute(ctx, DedicatedServersParams())
    container = ctx.get_node("dedicated:Moscow:server")
    assert container is not None
    assert container.metadata.kind == "dedicated_servers"
    parent_a = ctx.parent_of("host:1")
    parent_b = ctx.parent_of("host:2")
    assert parent_a is not None and parent_a.id == container.id
    assert parent_b is not None and parent_b.id == container.id


def test_servers_grouped_by_role_separately() -> None:
    hosts = [
        _server("1", role="app"),
        _server("2", role="app"),
        _server("3", role="db"),
        _server("4", role="db"),
    ]
    ctx = _ctx_with_servers(hosts)
    DedicatedServersRule().execute(ctx, DedicatedServersParams())
    assert ctx.get_node("dedicated:Moscow:app") is not None
    assert ctx.get_node("dedicated:Moscow:db") is not None
