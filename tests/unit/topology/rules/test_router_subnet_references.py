"""Unit tests for the router.subnet_references rule.

The rule's name is historic. It now emits a DIRECT link from the city-level
router to each subnet's localnet cloud (no REFERENCE node is created).
"""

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
    """Run all 5 prior rules so the tree state matches what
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


def test_outer_router_directly_linked_to_localnet() -> None:
    """City-level router serving a private subnet must get a DIRECT link to
    that subnet's localnet cloud, with no REFERENCE duplicate inside the
    container. Requires >=2 VMs in the subnet to trigger cloud creation."""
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
    nodes_before = {node.id for node in ctx.find_nodes()}
    links_before = len(ctx.tree.links)

    RouterSubnetReferencesRule().execute(ctx, RouterSubnetReferencesParams())

    container_id = "root/Russia/Moscow/vm/10.0.0.0%2F24"
    cloud_id = f"localnet:{container_id}"

    # No REFERENCE nodes were materialised.
    nodes_after = {node.id for node in ctx.find_nodes()}
    assert not any(nid.startswith("ref:") for nid in nodes_after - nodes_before)

    new_links = ctx.tree.links[links_before:]
    by_pair = {(link.source_id, link.target_id): link for link in new_links}
    assert ("host:100", cloud_id) in by_pair
    assert by_pair[("host:100", cloud_id)].label_placement == LabelPlacement.LINK_LINE


def test_inner_router_not_double_linked() -> None:
    """Single-subnet router that inner_placement moved into the subnet
    container is already a direct child of that container, so
    localnet.placement already linked it — the rule must not add another."""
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
    assert nodes_before == nodes_after
    assert ctx.tree.links[links_before:] == []


def test_multiple_subnets_get_links() -> None:
    """An outer router that serves two subnets, each with >=2 VMs, must be
    linked to BOTH subnets' localnet clouds directly."""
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
    cloud_a = f"localnet:{container_a}"
    cloud_b = f"localnet:{container_b}"
    pairs = {(link.source_id, link.target_id) for link in ctx.tree.links}
    assert ("host:100", cloud_a) in pairs
    assert ("host:100", cloud_b) in pairs


def test_container_without_localnet_no_link() -> None:
    """A container without a localnet cloud must NOT receive a router link."""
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
    links_before = len(ctx.tree.links)

    RouterSubnetReferencesRule().execute(ctx, RouterSubnetReferencesParams())

    assert ctx.tree.links[links_before:] == []


def test_non_matching_router_no_link() -> None:
    """A router that doesn't serve the subnet of the only VM container
    must not produce a link there."""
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
    links_before = len(ctx.tree.links)

    RouterSubnetReferencesRule().execute(ctx, RouterSubnetReferencesParams())

    new_links = ctx.tree.links[links_before:]
    assert all(link.source_id != "host:100" for link in new_links)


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
    """Non-default ``gateway_role`` must drive the same direct router→localnet
    link behaviour (>=2 workloads required to trigger cloud creation)."""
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
    cloud_id = f"localnet:{container_id}"
    by_pair = {(link.source_id, link.target_id): link for link in ctx.tree.links}
    assert ("host:100", cloud_id) in by_pair
    assert by_pair[("host:100", cloud_id)].label_placement == LabelPlacement.LINK_LINE


def test_link_uses_link_line_placement() -> None:
    """The direct router→localnet link must use ``LabelPlacement.LINK_LINE``
    (router→cloud convention for metric labels). Requires >=2 VMs."""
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
    cloud_id = f"localnet:{container_id}"
    matching = [
        link
        for link in ctx.tree.links
        if link.source_id == "host:100" and link.target_id == cloud_id
    ]
    assert len(matching) == 1
    assert matching[0].label_placement == LabelPlacement.LINK_LINE


def test_cross_city_same_cidr_links_only_to_local_router() -> None:
    """When two cities use the same /24, each subnet's localnet must only be
    linked to its own city's router — not to the other city's router.

    Each router is multi-subnet so ``router.inner_placement`` keeps it at
    city level — exercising ``router.subnet_references`` rather than the
    inner-router path through ``localnet.placement``."""
    router_a = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24", "10.99.0.0/24"],
    )
    router_b = build_enriched(
        host_id="200",
        location="Germany",
        city="Frankfurt",
        role="router",
        networks=["10.0.0.0/24", "10.99.1.0/24"],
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
        location="Germany",
        city="Frankfurt",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    vm_b2 = build_enriched(
        host_id="4",
        location="Germany",
        city="Frankfurt",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_priors([router_a, router_b, vm_a1, vm_a2, vm_b1, vm_b2])
    links_before = len(ctx.tree.links)

    RouterSubnetReferencesRule().execute(ctx, RouterSubnetReferencesParams())

    container_a = "root/Russia/Moscow/vm/10.0.0.0%2F24"
    container_b = "root/Germany/Frankfurt/vm/10.0.0.0%2F24"
    cloud_a = f"localnet:{container_a}"
    cloud_b = f"localnet:{container_b}"

    new_pairs = {(link.source_id, link.target_id) for link in ctx.tree.links[links_before:]}
    assert ("host:100", cloud_a) in new_pairs
    assert ("host:200", cloud_b) in new_pairs
    assert ("host:100", cloud_b) not in new_pairs
    assert ("host:200", cloud_a) not in new_pairs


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
