"""Unit tests for the router.subnet_references rule (Task 4.11)."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from tests.fixtures.enriched_hosts import build_enriched
from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    LabelPlacement,
    NodeMetadata,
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
from zabbix_automap.topology.rules.router_outer_connectivity import (
    RouterOuterConnectivityParams,
    RouterOuterConnectivityRule,
)
from zabbix_automap.topology.rules.router_subnet_references import (
    RouterSubnetReferencesParams,
    RouterSubnetReferencesRule,
)


def _empty_ctx(hosts: list[EnrichedHost]) -> TopologyContext:
    tree = TopologyTree(
        root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
    )
    return TopologyContext(hosts=hosts, tree=tree)


def _setup_with_priors(hosts: list[EnrichedHost]) -> TopologyContext:
    """Run all 7 prior rules so the tree state matches what
    router.subnet_references expects to consume."""
    ctx = _empty_ctx(hosts)
    with ctx.rule("initial_placement"):
        InitialPlacementRule().execute(ctx, InitialPlacementParams())
    with ctx.rule("hypervisor.subnet_subblocks"):
        HypervisorSubnetSubblocksRule().execute(ctx, HypervisorSubnetSubblocksParams())
    with ctx.rule("router.inner_placement"):
        RouterInnerPlacementRule().execute(ctx, RouterInnerPlacementParams())
    with ctx.rule("router.outer_connectivity"):
        RouterOuterConnectivityRule().execute(ctx, RouterOuterConnectivityParams())
    with ctx.rule("localnet.placement"):
        LocalnetPlacementRule().execute(ctx, LocalnetPlacementParams())
    return ctx


def test_protocol_attrs() -> None:
    rule = RouterSubnetReferencesRule()
    assert rule.name == "router.subnet_references"
    assert rule.priority == 240
    assert rule.description


def test_applies_to_when_routers_present() -> None:
    rule = RouterSubnetReferencesRule()
    assert rule.applies_to([build_enriched(role="router")]) is True


def test_applies_to_skips_when_no_routers() -> None:
    rule = RouterSubnetReferencesRule()
    assert rule.applies_to([build_enriched(role="vm")]) is False


def test_outer_router_gets_reference_inside_subnet_container() -> None:
    """Multi-subnet outer router must get a REFERENCE inside the subnet
    container that holds the localnet cloud, linked to the localnet.
    Requires >=2 VMs in the subnet to trigger cloud creation."""
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24", "10.0.1.0/24"],
    )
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
    ctx = _setup_with_priors([router, vm1, vm2])
    # Sanity: router is NOT a direct child of the subnet container — it's outer.
    parent = ctx.parent_of("host:100")
    assert parent is not None
    assert parent.id != "root/Russia/Moscow/vm/10.0.0.0%2F24"
    links_before = len(ctx.tree.links)

    RouterSubnetReferencesRule().execute(ctx, RouterSubnetReferencesParams())

    container_id = "root/Russia/Moscow/vm/10.0.0.0%2F24"
    cloud_id = f"localnet:{container_id}"
    ref_id = f"ref:host:100@{container_id}"
    ref = ctx.get_node(ref_id)
    assert ref is not None
    assert ref.node_type == NodeType.REFERENCE
    ref_parent = ctx.parent_of(ref_id)
    assert ref_parent is not None
    assert ref_parent.id == container_id

    new_links = ctx.tree.links[links_before:]
    by_pair = {(link.source_id, link.target_id): link for link in new_links}
    assert (ref_id, cloud_id) in by_pair
    assert by_pair[(ref_id, cloud_id)].label_placement == LabelPlacement.LINK_LINE


def test_inner_router_not_duplicated() -> None:
    """Single-subnet router that inner_placement moved into the subnet
    container is already a direct child — no REFERENCE must be created."""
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
    # Sanity: inner_placement DID move the router into the subnet container.
    parent = ctx.parent_of("host:100")
    assert parent is not None
    assert parent.id == "root/Russia/Moscow/vm/10.0.0.0%2F24"
    nodes_before = {node.id for node in ctx.find_nodes()}
    links_before = len(ctx.tree.links)

    RouterSubnetReferencesRule().execute(ctx, RouterSubnetReferencesParams())

    nodes_after = {node.id for node in ctx.find_nodes()}
    new_nodes = nodes_after - nodes_before
    assert not any(nid.startswith("ref:") for nid in new_nodes)
    assert ctx.tree.links[links_before:] == []


def test_multiple_subnets_get_refs() -> None:
    """An outer router that serves two subnets, each with >=2 VMs, must get a
    REFERENCE inside BOTH subnet containers."""
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24", "10.0.1.0/24"],
    )
    vm_a1 = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    vm_a2 = build_enriched(
        host_id="2",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    vm_b1 = build_enriched(
        host_id="3",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.1.0/24"],
    )
    vm_b2 = build_enriched(
        host_id="4",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.1.0/24"],
    )
    ctx = _setup_with_priors([router, vm_a1, vm_a2, vm_b1, vm_b2])

    RouterSubnetReferencesRule().execute(ctx, RouterSubnetReferencesParams())

    container_a = "root/Russia/Moscow/vm/10.0.0.0%2F24"
    container_b = "root/Russia/Moscow/vm/10.0.1.0%2F24"
    ref_a_id = f"ref:host:100@{container_a}"
    ref_b_id = f"ref:host:100@{container_b}"
    assert ctx.get_node(ref_a_id) is not None
    assert ctx.get_node(ref_b_id) is not None

    cloud_a = f"localnet:{container_a}"
    cloud_b = f"localnet:{container_b}"
    pairs = {(link.source_id, link.target_id) for link in ctx.tree.links}
    assert (ref_a_id, cloud_a) in pairs
    assert (ref_b_id, cloud_b) in pairs


def test_container_without_localnet_no_ref() -> None:
    """A container without VMs (no localnet cloud) must NOT get a router REFERENCE."""
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24"],
    )
    server = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="server",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_priors([router, server])
    nodes_before = {node.id for node in ctx.find_nodes()}

    RouterSubnetReferencesRule().execute(ctx, RouterSubnetReferencesParams())

    nodes_after = {node.id for node in ctx.find_nodes()}
    assert not any(nid.startswith("ref:") for nid in nodes_after - nodes_before)


def test_non_matching_router_no_ref() -> None:
    """A router that doesn't serve the subnet of the only VM container
    must not produce a REFERENCE there."""
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.99.0/24"],
    )
    vm = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_priors([router, vm])

    RouterSubnetReferencesRule().execute(ctx, RouterSubnetReferencesParams())

    container_id = "root/Russia/Moscow/vm/10.0.0.0%2F24"
    ref_id = f"ref:host:100@{container_id}"
    assert ctx.get_node(ref_id) is None


def test_reference_metadata_source_node_id() -> None:
    """The created REFERENCE node must point back to the original router
    via metadata.source_node_id. Requires >=2 VMs to trigger cloud creation."""
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24", "10.0.1.0/24"],
    )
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
    ctx = _setup_with_priors([router, vm1, vm2])

    RouterSubnetReferencesRule().execute(ctx, RouterSubnetReferencesParams())

    container_id = "root/Russia/Moscow/vm/10.0.0.0%2F24"
    ref = ctx.get_node(f"ref:host:100@{container_id}")
    assert ref is not None
    assert ref.node_type == NodeType.REFERENCE
    assert ref.metadata.source_node_id == "host:100"


def test_records_active_rule_in_provenance() -> None:
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24", "10.0.1.0/24"],
    )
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
    ctx = _setup_with_priors([router, vm1, vm2])
    links_before = len(ctx.tree.links)

    rule = RouterSubnetReferencesRule()
    with ctx.rule(rule.name):
        rule.execute(ctx, RouterSubnetReferencesParams())

    container_id = "root/Russia/Moscow/vm/10.0.0.0%2F24"
    ref = ctx.get_node(f"ref:host:100@{container_id}")
    assert ref is not None
    assert "router.subnet_references" in ref.metadata.applied_rules

    new_links = ctx.tree.links[links_before:]
    assert any(link.applied_rules == ["router.subnet_references"] for link in new_links)


def test_rejects_wrong_params_type() -> None:
    class Wrong(BaseModel):
        pass

    rule = RouterSubnetReferencesRule()
    ctx = _empty_ctx([])
    with pytest.raises(TypeError, match="RouterSubnetReferencesParams"):
        rule.execute(ctx, Wrong())


def test_custom_roles() -> None:
    """Non-default ``gateway_role`` must drive REFERENCE
    creation and the link to the localnet cloud (>=2 VMs required)."""
    edge = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="edge",
        networks=["10.0.0.0/24", "10.0.1.0/24"],
    )
    workload1 = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="workload",
        networks=["10.0.0.0/24"],
    )
    workload2 = build_enriched(
        host_id="2",
        location="Russia",
        city="Moscow",
        role="workload",
        networks=["10.0.0.0/24"],
    )
    ctx = _empty_ctx([edge, workload1, workload2])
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
    with ctx.rule("router.outer_connectivity"):
        RouterOuterConnectivityRule().execute(
            ctx, RouterOuterConnectivityParams(gateway_role="edge")
        )
    with ctx.rule("localnet.placement"):
        LocalnetPlacementRule().execute(
            ctx, LocalnetPlacementParams(vm_role="workload", gateway_role="edge")
        )

    RouterSubnetReferencesRule().execute(
        ctx,
        RouterSubnetReferencesParams(gateway_role="edge"),
    )

    container_id = "root/Russia/Moscow/workload/10.0.0.0%2F24"
    ref_id = f"ref:host:100@{container_id}"
    ref = ctx.get_node(ref_id)
    assert ref is not None
    assert ref.metadata.source_node_id == "host:100"
    cloud_id = f"localnet:{container_id}"
    by_pair = {(link.source_id, link.target_id): link for link in ctx.tree.links}
    assert (ref_id, cloud_id) in by_pair
    assert by_pair[(ref_id, cloud_id)].label_placement == LabelPlacement.LINK_LINE


def test_reference_link_uses_link_line_placement() -> None:
    """The link from the router REFERENCE to the localnet must use
    ``LabelPlacement.LINK_LINE`` (router→cloud convention). Requires >=2 VMs."""
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24", "10.0.1.0/24"],
    )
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
    ctx = _setup_with_priors([router, vm1, vm2])

    RouterSubnetReferencesRule().execute(ctx, RouterSubnetReferencesParams())

    container_id = "root/Russia/Moscow/vm/10.0.0.0%2F24"
    ref_id = f"ref:host:100@{container_id}"
    cloud_id = f"localnet:{container_id}"
    matching = [
        link for link in ctx.tree.links if link.source_id == ref_id and link.target_id == cloud_id
    ]
    assert len(matching) == 1
    assert matching[0].label_placement == LabelPlacement.LINK_LINE


def test_rule_registered_in_registry() -> None:
    from zabbix_automap.topology.rules import RULES

    assert "router.subnet_references" in RULES
    assert RULES["router.subnet_references"].rule_cls is RouterSubnetReferencesRule


class TestSubnetFromExtras:
    def test_subnet_read_from_metadata_extra(self) -> None:
        """The rule must read subnet from container.metadata.extra['subnet']
        even when no VM child exists yet."""
        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("setup"):
            block = ctx.ensure_container("root", "10.0.0.0/24", kind="subnet_subblock")
            block.metadata.extra["subnet"] = "10.0.0.0/24"

        rule = RouterSubnetReferencesRule()
        # Test the helper directly:
        assert rule._subnet_of_container(block) == "10.0.0.0/24"

    def test_returns_none_when_kind_not_subnet_subblock(self) -> None:
        block = HierarchyNode(
            id="x",
            label="Random",
            node_type=NodeType.CONTAINER,
            metadata=NodeMetadata(kind="city", extra={"subnet": "10.0.0.0/24"}),
        )
        rule = RouterSubnetReferencesRule()
        assert rule._subnet_of_container(block) is None
