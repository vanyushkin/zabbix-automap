"""Unit tests for the localnet.placement rule (Task 4.10)."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from tests.fixtures.enriched_hosts import build_enriched
from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    LabelPlacement,
    NodeType,
    TopologyTree,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.hypervisor_subnet_subblocks import (
    HypervisorSubnetSubblocksParams,
    HypervisorSubnetSubblocksRule,
)
from zabbix_automap.topology.rules.initial_placement import (
    InitialPlacementParams,
    InitialPlacementRule,
)
from zabbix_automap.topology.rules.localnet_placement import (
    LocalnetPlacementParams,
    LocalnetPlacementRule,
)
from zabbix_automap.topology.rules.router_inner_placement import (
    RouterInnerPlacementParams,
    RouterInnerPlacementRule,
)


def _empty_ctx(hosts: list[EnrichedHost]) -> TopologyContext:
    tree = TopologyTree(
        root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
    )
    return TopologyContext(hosts=hosts, tree=tree)


def _setup_with_priors(
    hosts: list[EnrichedHost], *, run_inner_placement: bool = True
) -> TopologyContext:
    """Run prior rules so the tree state matches what localnet.placement expects."""
    ctx = _empty_ctx(hosts)
    with ctx.rule("initial_placement"):
        InitialPlacementRule().execute(ctx, InitialPlacementParams())
    with ctx.rule("hypervisor.subnet_subblocks"):
        HypervisorSubnetSubblocksRule().execute(ctx, HypervisorSubnetSubblocksParams())
    if run_inner_placement:
        with ctx.rule("router.inner_placement"):
            RouterInnerPlacementRule().execute(ctx, RouterInnerPlacementParams())
    return ctx


def test_protocol_attrs() -> None:
    rule = LocalnetPlacementRule()
    assert rule.name == "localnet.placement"
    assert rule.priority == 230
    assert rule.description


def test_applies_to_when_vms_present() -> None:
    rule = LocalnetPlacementRule()
    assert rule.applies_to([build_enriched(role="vm")]) is True


def test_applies_to_skips_when_no_vms() -> None:
    rule = LocalnetPlacementRule()
    assert rule.applies_to([build_enriched(role="server")]) is False


def test_creates_localnet_in_subnet_container() -> None:
    """A VM inside a subnet sub-container gets a localnet cloud sibling under it."""
    vm = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_priors([vm])

    LocalnetPlacementRule().execute(ctx, LocalnetPlacementParams())

    container_id = "root/Russia/Moscow/vm/10.0.0.0%2F24"
    cloud_id = f"localnet:{container_id}"
    cloud = ctx.get_node(cloud_id)
    assert cloud is not None
    assert cloud.node_type == NodeType.LOCALNET
    assert cloud.label == "localnet\n10.0.0.0/24"
    cloud_parent = ctx.parent_of(cloud_id)
    assert cloud_parent is not None
    assert cloud_parent.id == container_id


def test_links_single_vm_to_localnet_with_node_placement() -> None:
    vm = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_priors([vm])
    links_before = len(ctx.tree.links)

    LocalnetPlacementRule().execute(ctx, LocalnetPlacementParams())

    new_links = ctx.tree.links[links_before:]
    assert len(new_links) == 1
    link = new_links[0]
    assert link.source_id == "host:1"
    assert link.target_id == "localnet:root/Russia/Moscow/vm/10.0.0.0%2F24"
    assert link.label_placement == LabelPlacement.NODE
    assert link.in_metric is None
    assert link.out_metric is None
    assert link.lca_node_id == ""


def test_multiple_vms_share_one_localnet() -> None:
    vm1 = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    vm2 = build_enriched(
        host_id="2",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    vm3 = build_enriched(
        host_id="3",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_priors([vm1, vm2, vm3])
    links_before = len(ctx.tree.links)

    LocalnetPlacementRule().execute(ctx, LocalnetPlacementParams())

    cloud_id = "localnet:root/Russia/Moscow/vm/10.0.0.0%2F24"
    cloud = ctx.get_node(cloud_id)
    assert cloud is not None

    new_links = ctx.tree.links[links_before:]
    sources = sorted(link.source_id for link in new_links if link.target_id == cloud_id)
    assert sources == ["host:1", "host:2", "host:3"]
    assert all(link.label_placement == LabelPlacement.NODE for link in new_links)


def test_inner_router_links_to_localnet_with_link_line_placement() -> None:
    """A single-subnet router that router.inner_placement moved into the subnet container
    must be linked to the localnet cloud with LINK_LINE placement."""
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24"],
    )
    vm = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_priors([router, vm])
    # Sanity: inner_placement actually moved the router into the subnet container.
    parent = ctx.parent_of("host:100")
    assert parent is not None
    assert parent.id == "root/Russia/Moscow/vm/10.0.0.0%2F24"
    links_before = len(ctx.tree.links)

    LocalnetPlacementRule().execute(ctx, LocalnetPlacementParams())

    cloud_id = "localnet:root/Russia/Moscow/vm/10.0.0.0%2F24"
    new_links = ctx.tree.links[links_before:]
    by_source = {link.source_id: link for link in new_links if link.target_id == cloud_id}
    assert "host:100" in by_source
    assert by_source["host:100"].label_placement == LabelPlacement.LINK_LINE
    assert "host:1" in by_source
    assert by_source["host:1"].label_placement == LabelPlacement.NODE


def test_no_localnet_for_container_without_vms() -> None:
    """A container that holds no VM children must NOT get a localnet cloud."""
    server = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="server",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_priors([server], run_inner_placement=False)
    nodes_before = {node.id for node in ctx.find_nodes()}

    LocalnetPlacementRule().execute(ctx, LocalnetPlacementParams())

    nodes_after = {node.id for node in ctx.find_nodes()}
    new_nodes = nodes_after - nodes_before
    assert not any(nid.startswith("localnet:") for nid in new_nodes)
    assert ctx.tree.links == []


def test_vm_without_networks_skipped() -> None:
    """A VM placed in a parent container but with no networks must not create a cloud."""
    vm = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=[],
    )
    ctx = _setup_with_priors([vm], run_inner_placement=False)
    links_before = len(ctx.tree.links)

    LocalnetPlacementRule().execute(ctx, LocalnetPlacementParams())

    new_links = ctx.tree.links[links_before:]
    assert new_links == []
    assert not any(node.node_type == NodeType.LOCALNET for node in ctx.find_nodes())


def test_multiple_subnet_containers_each_get_own_localnet() -> None:
    vm_a = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    vm_b = build_enriched(
        host_id="2",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.1.0/24"],
    )
    ctx = _setup_with_priors([vm_a, vm_b])

    LocalnetPlacementRule().execute(ctx, LocalnetPlacementParams())

    cloud_a_id = "localnet:root/Russia/Moscow/vm/10.0.0.0%2F24"
    cloud_b_id = "localnet:root/Russia/Moscow/vm/10.0.1.0%2F24"
    cloud_a = ctx.get_node(cloud_a_id)
    cloud_b = ctx.get_node(cloud_b_id)
    assert cloud_a is not None
    assert cloud_b is not None
    assert cloud_a is not cloud_b
    assert cloud_a.label == "localnet\n10.0.0.0/24"
    assert cloud_b.label == "localnet\n10.0.1.0/24"


def test_cloud_id_unique_across_containers() -> None:
    """Same subnet in two different cities → distinct localnet ids."""
    vm_msk = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    vm_spb = build_enriched(
        host_id="2",
        location="Russia",
        city="SPb",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_priors([vm_msk, vm_spb])

    LocalnetPlacementRule().execute(ctx, LocalnetPlacementParams())

    cloud_msk = ctx.get_node("localnet:root/Russia/Moscow/vm/10.0.0.0%2F24")
    cloud_spb = ctx.get_node("localnet:root/Russia/SPb/vm/10.0.0.0%2F24")
    assert cloud_msk is not None
    assert cloud_spb is not None
    assert cloud_msk is not cloud_spb


def test_records_active_rule_in_provenance() -> None:
    vm = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_priors([vm])
    links_before = len(ctx.tree.links)

    rule = LocalnetPlacementRule()
    with ctx.rule(rule.name):
        rule.execute(ctx, LocalnetPlacementParams())

    new_links = ctx.tree.links[links_before:]
    assert len(new_links) == 1
    assert new_links[0].applied_rules == ["localnet.placement"]

    cloud = ctx.get_node("localnet:root/Russia/Moscow/vm/10.0.0.0%2F24")
    assert cloud is not None
    assert "localnet.placement" in cloud.metadata.applied_rules


def test_rejects_wrong_params_type() -> None:
    class Wrong(BaseModel):
        pass

    rule = LocalnetPlacementRule()
    ctx = _empty_ctx([])
    with pytest.raises(TypeError, match="LocalnetPlacementParams"):
        rule.execute(ctx, Wrong())


def test_custom_vm_and_gateway_roles() -> None:
    """Non-default roles must drive both VM and inner-router link placement."""
    edge = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="edge",
        networks=["10.0.0.0/24"],
    )
    workload = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="workload",
        networks=["10.0.0.0/24"],
    )
    ctx = _empty_ctx([edge, workload])
    with ctx.rule("initial_placement"):
        InitialPlacementRule().execute(ctx, InitialPlacementParams(gateway_roles=["edge"]))
    with ctx.rule("hypervisor.subnet_subblocks"):
        HypervisorSubnetSubblocksRule().execute(
            ctx, HypervisorSubnetSubblocksParams(vm_role="workload")
        )
    with ctx.rule("router.inner_placement"):
        RouterInnerPlacementRule().execute(
            ctx, RouterInnerPlacementParams(router_role="edge", vm_role="workload")
        )
    # Sanity: edge moved into the subnet container next to the workload.
    parent = ctx.parent_of("host:100")
    assert parent is not None
    assert parent.id == "root/Russia/Moscow/workload/10.0.0.0%2F24"
    links_before = len(ctx.tree.links)

    LocalnetPlacementRule().execute(
        ctx, LocalnetPlacementParams(vm_role="workload", gateway_role="edge")
    )

    cloud_id = "localnet:root/Russia/Moscow/workload/10.0.0.0%2F24"
    cloud = ctx.get_node(cloud_id)
    assert cloud is not None
    new_links = ctx.tree.links[links_before:]
    by_source = {link.source_id: link for link in new_links if link.target_id == cloud_id}
    assert by_source["host:1"].label_placement == LabelPlacement.NODE
    assert by_source["host:100"].label_placement == LabelPlacement.LINK_LINE


def test_rule_registered_in_registry() -> None:
    from zabbix_automap.topology.rules import RULES

    assert "localnet.placement" in RULES
    assert RULES["localnet.placement"].rule_cls is LocalnetPlacementRule


class TestSubnetLocalnetKind:
    def test_subnet_localnet_carries_kind_and_subnet_extra(self) -> None:
        vm = build_enriched(
            host_id="1",
            location="Russia",
            city="Moscow",
            role="vm",
            networks=["10.0.0.0/24"],
        )
        ctx = _setup_with_priors([vm])
        rule = LocalnetPlacementRule()
        with ctx.rule(rule.name):
            rule.execute(ctx, LocalnetPlacementParams())
        cloud = next(n for n in ctx.find_nodes() if n.metadata.kind == "subnet_localnet")
        assert cloud.metadata.extra.get("subnet") == "10.0.0.0/24"
