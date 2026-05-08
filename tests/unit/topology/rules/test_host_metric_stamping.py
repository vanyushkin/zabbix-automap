from __future__ import annotations

from tests.fixtures.monitoring import build_facts
from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    ItemRef,
    LabelPlacement,
    NodeType,
    ResolvedField,
    TopologyLink,
    TopologyTree,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.host_metric_stamping import (
    HostMetricStampingParams,
    HostMetricStampingRule,
)


def _ctx_with_vm_to_localnet_link() -> TopologyContext:
    in_ref = ItemRef(item_id="11", technical_host="vm-x", key="net.if.in[eth0]")
    out_ref = ItemRef(item_id="12", technical_host="vm-x", key="net.if.out[eth0]")

    raw = build_facts(host_id="1", technical_name="vm-x")
    vm = EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value="vm", source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        networks=ResolvedField(value=[], source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        extras={
            "host_traffic_items": ResolvedField[object](
                value=(in_ref, out_ref),
                source="prefetch",
                confidence=1.0,
            ),
        },
    )

    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER)
    vm_node = HierarchyNode(id="host:1", label="vm-x", node_type=NodeType.HOST)
    cloud = HierarchyNode(id="localnet:Moscow:0", label="localnet", node_type=NodeType.LOCALNET)
    root.children = [vm_node, cloud]
    tree = TopologyTree(
        root=root,
        links=[
            TopologyLink(
                source_id="host:1",
                target_id="localnet:Moscow:0",
                lca_node_id="",
                in_metric=None,
                out_metric=None,
                label_placement=LabelPlacement.NODE,
            )
        ],
    )
    return TopologyContext(hosts=[vm], tree=tree)


def test_copies_refs_from_extras_to_source_node_metadata() -> None:
    ctx = _ctx_with_vm_to_localnet_link()
    HostMetricStampingRule().execute(ctx, HostMetricStampingParams())

    src = next(n for n in ctx.tree.root.children if n.id == "host:1")
    assert "in" in src.metadata.host_metrics
    assert "out" in src.metadata.host_metrics
    assert src.metadata.host_metrics["in"].key == "net.if.in[eth0]"
    assert src.metadata.host_metrics["out"].key == "net.if.out[eth0]"


def test_silences_link_label_placement_after_stamping() -> None:
    ctx = _ctx_with_vm_to_localnet_link()
    HostMetricStampingRule().execute(ctx, HostMetricStampingParams())

    assert ctx.tree.links[0].label_placement is LabelPlacement.NONE


def test_skips_links_without_NODE_placement() -> None:
    ctx = _ctx_with_vm_to_localnet_link()
    ctx.tree.links[0].label_placement = LabelPlacement.LINK_LINE
    HostMetricStampingRule().execute(ctx, HostMetricStampingParams())

    src = next(n for n in ctx.tree.root.children if n.id == "host:1")
    assert src.metadata.host_metrics == {}
    assert ctx.tree.links[0].label_placement is LabelPlacement.LINK_LINE


def test_priority_after_metric_stamping() -> None:
    from zabbix_automap.topology.rules.metric_stamping import MetricStampingRule

    assert HostMetricStampingRule().priority > MetricStampingRule().priority
