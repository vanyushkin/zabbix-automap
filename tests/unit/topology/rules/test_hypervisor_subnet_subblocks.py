"""Unit tests for the hypervisor.subnet_subblocks rule (Task 4.5)."""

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


def _empty_ctx(hosts: list[EnrichedHost]) -> TopologyContext:
    tree = TopologyTree(
        root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
    )
    return TopologyContext(hosts=hosts, tree=tree)


def _setup_with_initial_placement(hosts: list[EnrichedHost]) -> TopologyContext:
    """Run initial_placement so VMs are placed before the subnet rule runs."""
    ctx = _empty_ctx(hosts)
    with ctx.rule("initial_placement"):
        InitialPlacementRule().execute(ctx, InitialPlacementParams())
    return ctx


def test_protocol_attrs() -> None:
    rule = HypervisorSubnetSubblocksRule()
    assert rule.name == "hypervisor.subnet_subblocks"
    assert rule.priority == 100
    assert rule.description


def test_applies_to_when_vms_present() -> None:
    rule = HypervisorSubnetSubblocksRule()
    assert rule.applies_to([build_enriched(role="vm")]) is True


def test_applies_to_skips_when_no_vms() -> None:
    rule = HypervisorSubnetSubblocksRule()
    assert rule.applies_to([build_enriched(role="server")]) is False


def test_creates_subnet_subcontainer_and_moves_vm() -> None:
    """VM with single network is moved into a subnet sub-container."""
    vm = build_enriched(
        host_id="42",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_initial_placement([vm])

    # Before rule: VM is at /Russia/Moscow/vm
    vm_node_id = "host:42"
    vm_node = ctx.get_node(vm_node_id)
    assert vm_node is not None
    parent_before = ctx.parent_of(vm_node_id)
    assert parent_before is not None
    assert parent_before.id == "root/Russia/Moscow/vm"

    HypervisorSubnetSubblocksRule().execute(ctx, HypervisorSubnetSubblocksParams())

    parent_after = ctx.parent_of(vm_node_id)
    assert parent_after is not None
    assert parent_after.label == "10.0.0.0/24"
    assert parent_after.node_type == NodeType.CONTAINER
    assert parent_after.id == "root/Russia/Moscow/vm/10.0.0.0%2F24"


def test_multiple_vms_same_subnet_share_container() -> None:
    vm1 = build_enriched(
        host_id="1", role="vm", location="Russia", city="Moscow", networks=["10.0.0.0/24"]
    )
    vm2 = build_enriched(
        host_id="2", role="vm", location="Russia", city="Moscow", networks=["10.0.0.0/24"]
    )
    ctx = _setup_with_initial_placement([vm1, vm2])

    HypervisorSubnetSubblocksRule().execute(ctx, HypervisorSubnetSubblocksParams())

    p1 = ctx.parent_of("host:1")
    p2 = ctx.parent_of("host:2")
    assert p1 is not None and p2 is not None
    assert p1.id == p2.id


def test_vms_different_subnets_different_containers() -> None:
    vm1 = build_enriched(
        host_id="1", role="vm", location="Russia", city="Moscow", networks=["10.0.0.0/24"]
    )
    vm2 = build_enriched(
        host_id="2", role="vm", location="Russia", city="Moscow", networks=["10.0.1.0/24"]
    )
    ctx = _setup_with_initial_placement([vm1, vm2])

    HypervisorSubnetSubblocksRule().execute(ctx, HypervisorSubnetSubblocksParams())

    p1 = ctx.parent_of("host:1")
    p2 = ctx.parent_of("host:2")
    assert p1 is not None and p2 is not None
    assert p1.id != p2.id


def test_vm_with_no_networks_is_not_moved() -> None:
    vm = build_enriched(host_id="1", role="vm", location="Russia", city="Moscow", networks=[])
    ctx = _setup_with_initial_placement([vm])

    HypervisorSubnetSubblocksRule().execute(ctx, HypervisorSubnetSubblocksParams())

    parent = ctx.parent_of("host:1")
    assert parent is not None
    assert parent.id == "root/Russia/Moscow/vm"


def test_vm_with_multiple_networks_skipped_by_default() -> None:
    """Default require_single_network=True skips VMs spanning multiple subnets."""
    vm = build_enriched(
        host_id="1",
        role="vm",
        location="Russia",
        city="Moscow",
        networks=["10.0.0.0/24", "10.0.1.0/24"],
    )
    ctx = _setup_with_initial_placement([vm])

    HypervisorSubnetSubblocksRule().execute(ctx, HypervisorSubnetSubblocksParams())

    parent = ctx.parent_of("host:1")
    assert parent is not None
    assert parent.id == "root/Russia/Moscow/vm"


def test_non_vm_hosts_not_touched() -> None:
    server = build_enriched(
        host_id="1", role="server", location="Russia", city="Moscow", networks=["10.0.0.0/24"]
    )
    ctx = _setup_with_initial_placement([server])

    HypervisorSubnetSubblocksRule().execute(ctx, HypervisorSubnetSubblocksParams())

    parent = ctx.parent_of("host:1")
    assert parent is not None
    assert parent.id == "root/Russia/Moscow/server"


def test_records_active_rule_in_provenance() -> None:
    vm = build_enriched(
        host_id="1", role="vm", location="Russia", city="Moscow", networks=["10.0.0.0/24"]
    )
    ctx = _setup_with_initial_placement([vm])

    rule = HypervisorSubnetSubblocksRule()
    with ctx.rule(rule.name):
        rule.execute(ctx, HypervisorSubnetSubblocksParams())

    vm_node = ctx.get_node("host:1")
    assert vm_node is not None
    assert "hypervisor.subnet_subblocks" in vm_node.metadata.applied_rules


def test_rejects_wrong_params_type() -> None:
    class Wrong(BaseModel):
        pass

    rule = HypervisorSubnetSubblocksRule()
    ctx = _empty_ctx([])
    with pytest.raises(TypeError, match="HypervisorSubnetSubblocksParams"):
        rule.execute(ctx, Wrong())


def test_custom_vm_role() -> None:
    """Allow non-default role label for what counts as 'a VM' (e.g., 'guest')."""
    guest = build_enriched(
        host_id="1", role="guest", location="Russia", city="Moscow", networks=["10.0.0.0/24"]
    )
    ctx = _setup_with_initial_placement([guest])

    HypervisorSubnetSubblocksRule().execute(ctx, HypervisorSubnetSubblocksParams(vm_role="guest"))

    parent = ctx.parent_of("host:1")
    assert parent is not None
    assert parent.label == "10.0.0.0/24"


def test_rule_registered_in_registry() -> None:
    from zabbix_automap.topology.rules import RULES

    assert "hypervisor.subnet_subblocks" in RULES
    assert RULES["hypervisor.subnet_subblocks"].rule_cls is HypervisorSubnetSubblocksRule


class TestSubnetSubblockKind:
    def test_subnet_container_is_marked_subnet_subblock_with_subnet_extra(self) -> None:
        vm = build_enriched(
            host_id="42",
            location="Russia",
            city="Moscow",
            role="vm",
            networks=["10.0.0.0/24"],
        )
        ctx = _setup_with_initial_placement([vm])
        rule = HypervisorSubnetSubblocksRule()
        with ctx.rule(rule.name):
            rule.execute(ctx, HypervisorSubnetSubblocksParams())
        subblock = next(n for n in ctx.find_nodes() if n.metadata.kind == "subnet_subblock")
        assert subblock.metadata.extra.get("subnet") == "10.0.0.0/24"
