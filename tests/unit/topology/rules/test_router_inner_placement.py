"""Unit tests for the router.inner_placement rule (Task 4.6)."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from tests.fixtures.enriched_hosts import build_enriched
from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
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
from zabbix_automap.topology.rules.router_inner_placement import (
    RouterInnerPlacementParams,
    RouterInnerPlacementRule,
)


def _empty_ctx(hosts: list[EnrichedHost]) -> TopologyContext:
    tree = TopologyTree(
        root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
    )
    return TopologyContext(hosts=hosts, tree=tree)


def _setup_with_prior_rules(hosts: list[EnrichedHost]) -> TopologyContext:
    """Run initial_placement and hypervisor.subnet_subblocks first so the
    state matches what router.inner_placement expects."""
    ctx = _empty_ctx(hosts)
    with ctx.rule("initial_placement"):
        InitialPlacementRule().execute(ctx, InitialPlacementParams())
    with ctx.rule("hypervisor.subnet_subblocks"):
        HypervisorSubnetSubblocksRule().execute(ctx, HypervisorSubnetSubblocksParams())
    return ctx


def test_protocol_attrs() -> None:
    rule = RouterInnerPlacementRule()
    assert rule.name == "router.inner_placement"
    assert rule.priority == 110
    assert rule.description


def test_applies_to_when_routers_present() -> None:
    rule = RouterInnerPlacementRule()
    assert rule.applies_to([build_enriched(role="router")]) is True


def test_applies_to_skips_when_no_routers() -> None:
    rule = RouterInnerPlacementRule()
    assert rule.applies_to([build_enriched(role="server")]) is False


def test_moves_router_into_unique_subnet_container() -> None:
    """Router serving exactly one subnet that maps to one VM container is moved in."""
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
    ctx = _setup_with_prior_rules([router, vm])

    # Sanity: router started in /Russia/Moscow (flattened — no role container);
    # VM lives in subnet sub-container.
    router_node_id = "host:100"
    parent_before = ctx.parent_of(router_node_id)
    assert parent_before is not None
    assert parent_before.id == "root/Russia/Moscow"
    vm_parent = ctx.parent_of("host:1")
    assert vm_parent is not None
    assert vm_parent.id == "root/Russia/Moscow/vm/10.0.0.0%2F24"

    RouterInnerPlacementRule().execute(ctx, RouterInnerPlacementParams())

    parent_after = ctx.parent_of(router_node_id)
    assert parent_after is not None
    assert parent_after.id == "root/Russia/Moscow/vm/10.0.0.0%2F24"


def test_skips_router_with_multiple_subnets() -> None:
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24", "10.0.1.0/24"],
    )
    vm = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_prior_rules([router, vm])

    RouterInnerPlacementRule().execute(ctx, RouterInnerPlacementParams())

    parent = ctx.parent_of("host:100")
    assert parent is not None
    assert parent.id == "root/Russia/Moscow"


def test_skips_router_with_no_subnets() -> None:
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=[],
    )
    vm = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_prior_rules([router, vm])

    RouterInnerPlacementRule().execute(ctx, RouterInnerPlacementParams())

    parent = ctx.parent_of("host:100")
    assert parent is not None
    assert parent.id == "root/Russia/Moscow"


def test_moves_into_same_city_subnet_when_other_city_uses_same_cidr() -> None:
    """Two VMs in different cities both on 10.0.0.0/24 yield two distinct
    subnet containers — the router must be moved into ITS OWN city's
    container, not the other city's. The cross-city candidate is filtered
    out by the tenant-ancestor check that prevents
    ``internet.clouds`` from later misattributing a third Internet cloud."""
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24"],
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
        city="SPb",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_prior_rules([router, vm1, vm2])

    # Sanity: VMs ended up in different subnet sub-containers.
    p1 = ctx.parent_of("host:1")
    p2 = ctx.parent_of("host:2")
    assert p1 is not None and p2 is not None
    assert p1.id != p2.id

    RouterInnerPlacementRule().execute(ctx, RouterInnerPlacementParams())

    parent = ctx.parent_of("host:100")
    assert parent is not None
    assert parent.id == "root/Russia/Moscow/vm/10.0.0.0%2F24"


def test_skips_when_no_vms_on_subnet() -> None:
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.99.0.0/24"],
    )
    vm = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_prior_rules([router, vm])

    RouterInnerPlacementRule().execute(ctx, RouterInnerPlacementParams())

    parent = ctx.parent_of("host:100")
    assert parent is not None
    assert parent.id == "root/Russia/Moscow"


def test_records_active_rule_in_provenance() -> None:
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
    ctx = _setup_with_prior_rules([router, vm])

    rule = RouterInnerPlacementRule()
    with ctx.rule(rule.name):
        rule.execute(ctx, RouterInnerPlacementParams())

    router_node = ctx.get_node("host:100")
    assert router_node is not None
    assert "router.inner_placement" in router_node.metadata.applied_rules


def test_rejects_wrong_params_type() -> None:
    class Wrong(BaseModel):
        pass

    rule = RouterInnerPlacementRule()
    ctx = _empty_ctx([])
    with pytest.raises(TypeError, match="RouterInnerPlacementParams"):
        rule.execute(ctx, Wrong())


def test_custom_vm_role() -> None:
    """Allow a non-default vm_role for what counts as 'a VM'."""
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24"],
    )
    guest = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="guest",
        networks=["10.0.0.0/24"],
    )
    ctx = _empty_ctx([router, guest])
    with ctx.rule("initial_placement"):
        InitialPlacementRule().execute(ctx, InitialPlacementParams())
    with ctx.rule("hypervisor.subnet_subblocks"):
        HypervisorSubnetSubblocksRule().execute(
            ctx, HypervisorSubnetSubblocksParams(vm_role="guest")
        )

    RouterInnerPlacementRule().execute(ctx, RouterInnerPlacementParams(vm_role="guest"))

    parent = ctx.parent_of("host:100")
    assert parent is not None
    assert parent.id == "root/Russia/Moscow/guest/10.0.0.0%2F24"


def test_non_router_hosts_not_touched() -> None:
    server = build_enriched(
        host_id="50",
        location="Russia",
        city="Moscow",
        role="server",
        networks=["10.0.0.0/24"],
    )
    vm = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_prior_rules([server, vm])

    RouterInnerPlacementRule().execute(ctx, RouterInnerPlacementParams())

    parent = ctx.parent_of("host:50")
    assert parent is not None
    assert parent.id == "root/Russia/Moscow/server"


def test_rule_registered_in_registry() -> None:
    from zabbix_automap.topology.rules import RULES

    assert "router.inner_placement" in RULES
    assert RULES["router.inner_placement"].rule_cls is RouterInnerPlacementRule
