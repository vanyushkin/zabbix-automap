"""InternetCloudsRule v2: max two shared clouds per city (:wan, :edge)."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    LabelPlacement,
    NodeMetadata,
    NodeType,
    TopologyTree,
)
from zabbix_automap.contracts.enriched import EnrichedHost, ResolvedField
from zabbix_automap.contracts.facts import RawHostFacts
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.internet_clouds import (
    InternetCloudsParams,
    InternetCloudsRule,
)


def _host(
    host_id: str,
    role: str,
    city: str = "Moscow",
    *,
    tags: dict[str, list[str]] | None = None,
    extras: dict[str, ResolvedField[object]] | None = None,
    addressing: str | None = None,
) -> EnrichedHost:
    raw_tags = dict(tags) if tags else {}
    if addressing is not None:
        raw_tags.setdefault("automap.addressing", [addressing])
    raw = RawHostFacts(
        source="z",
        host_id=host_id,
        technical_name=f"h-{host_id}",
        display_name=f"h-{host_id}",
        interfaces=[],
        inventory={},
        tags=raw_tags,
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
        extras=extras or {},
    )


def _city_tree(city: str, hosts: list[EnrichedHost]) -> TopologyContext:
    city_container = HierarchyNode(
        id=f"city:{city}",
        label=city,
        node_type=NodeType.CONTAINER,
        metadata=NodeMetadata(kind="city"),
    )
    for h in hosts:
        node = HierarchyNode(
            id=f"host:{h.raw.host_id}",
            label=h.raw.display_name,
            node_type=NodeType.GATEWAY if h.role and h.role.value == "router" else NodeType.HOST,
            metadata=NodeMetadata(host=h),
        )
        city_container.children.append(node)
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[city_container],
    )
    return TopologyContext(hosts=hosts, tree=TopologyTree(root=root, links=[]))


def test_router_only_city_gets_only_wan_cloud() -> None:
    ctx = _city_tree("Moscow", [_host("1", role="router")])
    InternetCloudsRule().execute(ctx, InternetCloudsParams())
    ids = {n.id for n in ctx.find_nodes(node_type=NodeType.INTERNET)}
    assert ids == {"internet:Moscow:wan"}


def test_edge_only_city_gets_only_edge_cloud_with_left_edge_hint() -> None:
    ctx = _city_tree(
        "Moscow",
        [
            _host("2", role="hypervisor"),
            _host("3", role="server", addressing="public"),
        ],
    )
    InternetCloudsRule().execute(ctx, InternetCloudsParams())
    clouds = ctx.find_nodes(node_type=NodeType.INTERNET)
    assert len(clouds) == 1
    edge = clouds[0]
    assert edge.id == "internet:Moscow:edge"
    assert edge.metadata.geometry_hint == "left-edge"


def test_mixed_city_gets_both_clouds_independent() -> None:
    ctx = _city_tree(
        "Moscow",
        [_host("1", role="router"), _host("2", role="hypervisor")],
    )
    InternetCloudsRule().execute(ctx, InternetCloudsParams())
    ids = {n.id for n in ctx.find_nodes(node_type=NodeType.INTERNET)}
    assert ids == {"internet:Moscow:wan", "internet:Moscow:edge"}
    pair_ids = {(link.source_id, link.target_id) for link in ctx.tree.links}
    assert ("internet:Moscow:wan", "internet:Moscow:edge") not in pair_ids
    assert ("internet:Moscow:edge", "internet:Moscow:wan") not in pair_ids


def test_no_per_host_clouds_created_anymore() -> None:
    ctx = _city_tree(
        "Moscow",
        [_host("1", role="router"), _host("2", role="hypervisor")],
    )
    InternetCloudsRule().execute(ctx, InternetCloudsParams())
    leftover = [
        n for n in ctx.find_nodes(node_type=NodeType.INTERNET) if n.id.startswith("internet:host:")
    ]
    assert leftover == []


def test_router_link_uses_link_line_placement() -> None:
    ctx = _city_tree("Moscow", [_host("1", role="router")])
    InternetCloudsRule().execute(ctx, InternetCloudsParams())
    link = ctx.find_link("host:1", "internet:Moscow:wan")
    assert link is not None
    assert link.label_placement == LabelPlacement.LINK_LINE


def test_private_server_does_not_attach_to_edge() -> None:
    ctx = _city_tree("Moscow", [_host("9", role="server", addressing="private")])
    InternetCloudsRule().execute(ctx, InternetCloudsParams())
    assert ctx.find_nodes(node_type=NodeType.INTERNET) == []


def test_wan_cloud_carries_geometry_hint_right_edge() -> None:
    """Per design: Internet:wan should anchor to the right edge of its city
    so router (also right-side) sits next to it without crossings."""
    from tests.fixtures.enriched_hosts import build_enriched

    router = build_enriched(
        host_id="1",
        technical_name="r",
        role="router",
        location="L",
        city="Moscow",
    )
    ctx = _city_tree("Moscow", [router])

    InternetCloudsRule().execute(ctx, InternetCloudsParams())

    wan = next(n for n in ctx.find_nodes(node_type=NodeType.INTERNET) if n.id.endswith(":wan"))
    assert wan.metadata.geometry_hint == "right-edge"
