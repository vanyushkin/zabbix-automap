"""vpn_localnet_links: dashed link from server to localnet target."""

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
from zabbix_automap.topology.rules.vpn_localnet_links import (
    VpnLocalnetLinksParams,
    VpnLocalnetLinksRule,
)


def _server(host_id: str, vpn_segment: str | None) -> EnrichedHost:
    tags: dict[str, list[str]] = {"automap.primitive": ["server"]}
    if vpn_segment:
        tags["automap.vpn_localnet"] = [vpn_segment]
    raw = RawHostFacts(
        source="z",
        host_id=host_id,
        technical_name=f"srv-{host_id}",
        display_name=f"srv-{host_id}",
        interfaces=[],
        inventory={},
        tags=tags,
        macros={},
        groups=[],
        items=[],
    )
    return EnrichedHost(
        raw=raw,
        location=None,
        city=ResolvedField(value="Moscow", source="x", confidence=1.0),
        role=ResolvedField(value="server", source="x", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="x", confidence=1.0),
        networks=ResolvedField(value=[], source="x", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="x", confidence=1.0),
    )


def _build_ctx(
    hosts: list[EnrichedHost],
    *,
    localnet_node_for_segment: dict[str, str] | None = None,
    router_node_for_segment: dict[str, str] | None = None,
) -> TopologyContext:
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER)
    city = HierarchyNode(
        id="city:Moscow",
        label="Moscow",
        node_type=NodeType.CONTAINER,
        metadata=NodeMetadata(kind="city"),
    )
    root.children.append(city)
    for h in hosts:
        city.children.append(
            HierarchyNode(
                id=f"host:{h.raw.host_id}",
                label=h.raw.display_name,
                node_type=NodeType.HOST,
                metadata=NodeMetadata(host=h),
            )
        )
    for segment, node_id in (localnet_node_for_segment or {}).items():
        city.children.append(
            HierarchyNode(
                id=node_id,
                label=f"localnet\n{segment}",
                node_type=NodeType.LOCALNET,
                metadata=NodeMetadata(kind="subnet_localnet", extra={"subnet": segment}),
            )
        )
    for segment, router_id in (router_node_for_segment or {}).items():
        city.children.append(
            HierarchyNode(
                id=router_id,
                label=f"r-{segment}",
                node_type=NodeType.GATEWAY,
            )
        )
    return TopologyContext(hosts=hosts, tree=TopologyTree(root=root, links=[]))


def test_vpn_link_to_existing_localnet_cloud() -> None:
    hosts = [_server("1", vpn_segment="office-net")]
    ctx = _build_ctx(
        hosts,
        localnet_node_for_segment={"office-net": "localnet:city:Moscow/cluster"},
    )
    VpnLocalnetLinksRule().execute(ctx, VpnLocalnetLinksParams())
    link = ctx.find_link("host:1", "localnet:city:Moscow/cluster")
    assert link is not None


def test_vpn_link_falls_back_to_router_when_no_cloud() -> None:
    hosts = [_server("1", vpn_segment="office-net")]
    ctx = _build_ctx(
        hosts,
        router_node_for_segment={"office-net": "host:r-office"},
    )
    VpnLocalnetLinksRule().execute(ctx, VpnLocalnetLinksParams())
    assert ctx.find_link("host:1", "host:r-office") is not None


def test_no_vpn_tag_no_link() -> None:
    hosts = [_server("1", vpn_segment=None)]
    ctx = _build_ctx(hosts)
    VpnLocalnetLinksRule().execute(ctx, VpnLocalnetLinksParams())
    assert ctx.tree.links == []


def test_unknown_segment_skips_silently() -> None:
    hosts = [_server("1", vpn_segment="missing-net")]
    ctx = _build_ctx(hosts)  # no localnet, no router
    VpnLocalnetLinksRule().execute(ctx, VpnLocalnetLinksParams())
    assert ctx.tree.links == []


def test_vpn_link_carries_label_override_from_automap_vpn_ip_tag() -> None:
    """The dashed link gets the server's automap.vpn_ip on label_override."""
    from tests.fixtures.monitoring import build_facts
    from zabbix_automap.contracts import (
        EnrichedHost,
        HierarchyNode,
        NodeMetadata,
        NodeType,
        ResolvedField,
        TopologyTree,
    )
    from zabbix_automap.topology.context import TopologyContext
    from zabbix_automap.topology.rules.vpn_localnet_links import (
        VpnLocalnetLinksParams,
        VpnLocalnetLinksRule,
    )

    raw = build_facts(
        host_id="1",
        technical_name="server-fra-00",
        tags={
            "automap.primitive": ["server"],
            "automap.vpn_localnet": ["10.0.0.0/24"],
            "automap.vpn_ip": ["10.0.0.50"],
        },
    )
    server = EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value="server", source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        networks=ResolvedField(value=[], source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
    )
    root = HierarchyNode(id="root", label="r", node_type=NodeType.CONTAINER)
    cloud = HierarchyNode(
        id="localnet:fra",
        label="ln",
        node_type=NodeType.LOCALNET,
        metadata=NodeMetadata(extra={"subnet": "10.0.0.0/24"}),
    )
    server_node = HierarchyNode(id="host:1", label="server", node_type=NodeType.HOST)
    root.children = [server_node, cloud]
    tree = TopologyTree(root=root)
    ctx = TopologyContext(hosts=[server], tree=tree)

    VpnLocalnetLinksRule().execute(ctx, VpnLocalnetLinksParams())

    assert len(ctx.tree.links) == 1
    assert ctx.tree.links[0].label_override == "10.0.0.50"


def test_vpn_link_stamps_metric_refs_from_extras() -> None:
    """When extras['vpn_traffic_items'] has refs, they land on the link."""
    from tests.fixtures.monitoring import build_facts
    from zabbix_automap.contracts import (
        EnrichedHost,
        HierarchyNode,
        ItemRef,
        NodeMetadata,
        NodeType,
        ResolvedField,
        TopologyTree,
    )
    from zabbix_automap.topology.context import TopologyContext
    from zabbix_automap.topology.rules.vpn_localnet_links import (
        VpnLocalnetLinksParams,
        VpnLocalnetLinksRule,
    )

    in_ref = ItemRef(item_id="21", technical_host="server-fra-00", key="net.if.in[tun0]")
    out_ref = ItemRef(item_id="22", technical_host="server-fra-00", key="net.if.out[tun0]")

    raw = build_facts(
        host_id="1",
        technical_name="server-fra-00",
        tags={
            "automap.primitive": ["server"],
            "automap.vpn_localnet": ["10.0.0.0/24"],
            "automap.vpn_ip": ["10.0.0.50"],
        },
    )
    server = EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value="server", source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        networks=ResolvedField(value=[], source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        extras={
            "vpn_traffic_items": ResolvedField[object](
                value=(in_ref, out_ref),
                source="prefetch",
                confidence=1.0,
            ),
        },
    )
    root = HierarchyNode(id="root", label="r", node_type=NodeType.CONTAINER)
    cloud = HierarchyNode(
        id="localnet:fra",
        label="ln",
        node_type=NodeType.LOCALNET,
        metadata=NodeMetadata(extra={"subnet": "10.0.0.0/24"}),
    )
    server_node = HierarchyNode(id="host:1", label="server", node_type=NodeType.HOST)
    root.children = [server_node, cloud]
    tree = TopologyTree(root=root)
    ctx = TopologyContext(hosts=[server], tree=tree)

    VpnLocalnetLinksRule().execute(ctx, VpnLocalnetLinksParams())

    link = ctx.tree.links[0]
    assert link.in_metric is in_ref
    assert link.out_metric is out_ref


def test_vpn_link_label_override_empty_when_no_vpn_ip_tag() -> None:
    """A server with vpn_localnet but no vpn_ip tag still gets a link, but
    label_override stays empty so the renderer falls back to 'VPN'."""
    from tests.fixtures.monitoring import build_facts
    from zabbix_automap.contracts import (
        EnrichedHost,
        HierarchyNode,
        NodeMetadata,
        NodeType,
        ResolvedField,
        TopologyTree,
    )
    from zabbix_automap.topology.context import TopologyContext
    from zabbix_automap.topology.rules.vpn_localnet_links import (
        VpnLocalnetLinksParams,
        VpnLocalnetLinksRule,
    )

    raw = build_facts(
        host_id="1",
        technical_name="server-fra-00",
        tags={
            "automap.primitive": ["server"],
            "automap.vpn_localnet": ["10.0.0.0/24"],
        },
    )
    server = EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value="server", source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        networks=ResolvedField(value=[], source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
    )
    root = HierarchyNode(id="root", label="r", node_type=NodeType.CONTAINER)
    cloud = HierarchyNode(
        id="localnet:fra",
        label="ln",
        node_type=NodeType.LOCALNET,
        metadata=NodeMetadata(extra={"subnet": "10.0.0.0/24"}),
    )
    server_node = HierarchyNode(id="host:1", label="server", node_type=NodeType.HOST)
    root.children = [server_node, cloud]
    tree = TopologyTree(root=root)
    ctx = TopologyContext(hosts=[server], tree=tree)

    VpnLocalnetLinksRule().execute(ctx, VpnLocalnetLinksParams())

    assert len(ctx.tree.links) == 1
    assert ctx.tree.links[0].label_override == ""
