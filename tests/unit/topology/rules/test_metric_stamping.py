"""metric_stamping: read extras['wan_items'], stamp ItemRef on router link."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    ItemRef,
    LabelPlacement,
    NodeMetadata,
    NodeType,
    TopologyTree,
)
from zabbix_automap.contracts.enriched import EnrichedHost, ResolvedField
from zabbix_automap.contracts.facts import RawHostFacts
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.metric_stamping import (
    MetricStampingParams,
    MetricStampingRule,
)


def _router_with_extras(*, with_items: bool) -> EnrichedHost:
    raw = RawHostFacts(
        source="z",
        host_id="100",
        technical_name="rtr",
        display_name="rtr",
        interfaces=[],
        inventory={},
        tags={},
        macros={},
        groups=[],
        items=[],
    )
    extras: dict[str, ResolvedField[object]] = {}
    if with_items:
        extras["wan_items"] = ResolvedField[object](
            value=(
                ItemRef(item_id="i1", technical_host="rtr", key="net.if.in[eth0]"),
                ItemRef(item_id="i2", technical_host="rtr", key="net.if.out[eth0]"),
            ),
            source="zabbix.fetch_items",
            confidence=1.0,
        )
    return EnrichedHost(
        raw=raw,
        location=None,
        city=ResolvedField(value="Moscow", source="x", confidence=1.0),
        role=ResolvedField(value="router", source="x", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="x", confidence=1.0),
        networks=ResolvedField(value=[], source="x", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="x", confidence=1.0),
        extras=extras,
    )


def _ctx_with_router_and_wan(host: EnrichedHost) -> TopologyContext:
    city = HierarchyNode(
        id="city:Moscow",
        label="Moscow",
        node_type=NodeType.CONTAINER,
        metadata=NodeMetadata(kind="city"),
    )
    city.children.append(
        HierarchyNode(
            id="host:100",
            label=host.raw.display_name,
            node_type=NodeType.GATEWAY,
            metadata=NodeMetadata(host=host),
        )
    )
    city.children.append(
        HierarchyNode(
            id="internet:Moscow:wan",
            label="Internet",
            node_type=NodeType.INTERNET,
            metadata=NodeMetadata(kind="internet_cloud"),
        )
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[city],
    )
    ctx = TopologyContext(hosts=[host], tree=TopologyTree(root=root, links=[]))
    ctx.add_link(
        "host:100",
        "internet:Moscow:wan",
        label_placement=LabelPlacement.LINK_LINE,
    )
    return ctx


def test_metric_stamping_populates_link_when_extras_present() -> None:
    h = _router_with_extras(with_items=True)
    ctx = _ctx_with_router_and_wan(h)
    MetricStampingRule().execute(ctx, MetricStampingParams())
    link = ctx.find_link("host:100", "internet:Moscow:wan")
    assert link is not None
    assert link.in_metric is not None
    assert link.in_metric.key == "net.if.in[eth0]"
    assert link.out_metric is not None
    assert link.out_metric.key == "net.if.out[eth0]"


def test_metric_stamping_skips_when_extras_missing() -> None:
    h = _router_with_extras(with_items=False)
    ctx = _ctx_with_router_and_wan(h)
    MetricStampingRule().execute(ctx, MetricStampingParams())
    link = ctx.find_link("host:100", "internet:Moscow:wan")
    assert link is not None
    assert link.in_metric is None
    assert link.out_metric is None


def test_metric_stamping_skips_when_link_missing() -> None:
    h = _router_with_extras(with_items=True)
    city = HierarchyNode(
        id="city:Moscow",
        label="Moscow",
        node_type=NodeType.CONTAINER,
        metadata=NodeMetadata(kind="city"),
    )
    city.children.append(
        HierarchyNode(
            id="host:100",
            label="rtr",
            node_type=NodeType.GATEWAY,
            metadata=NodeMetadata(host=h),
        )
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[city],
    )
    ctx = TopologyContext(hosts=[h], tree=TopologyTree(root=root, links=[]))
    # No :wan node, no link. The rule must not raise.
    MetricStampingRule().execute(ctx, MetricStampingParams())
    assert ctx.tree.links == []


def test_metric_stamping_records_provenance() -> None:
    h = _router_with_extras(with_items=True)
    ctx = _ctx_with_router_and_wan(h)
    MetricStampingRule().execute(ctx, MetricStampingParams())
    link = ctx.find_link("host:100", "internet:Moscow:wan")
    assert link is not None
    assert "metric_stamping" in link.applied_rules
