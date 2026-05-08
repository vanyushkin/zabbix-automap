"""Unit tests for the router.outer_connectivity rule (Task 4.9)."""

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
from zabbix_automap.topology.rules.router_inner_placement import (
    RouterInnerPlacementParams,
    RouterInnerPlacementRule,
)
from zabbix_automap.topology.rules.router_outer_connectivity import (
    RouterOuterConnectivityParams,
    RouterOuterConnectivityRule,
    _is_inner_router,
)


def _empty_ctx(hosts: list[EnrichedHost]) -> TopologyContext:
    tree = TopologyTree(
        root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
    )
    return TopologyContext(hosts=hosts, tree=tree)


def _setup_with_prior_rules(hosts: list[EnrichedHost]) -> TopologyContext:
    """Run initial_placement → hypervisor.subnet_subblocks → router.inner_placement
    so the tree state matches what router.outer_connectivity expects."""
    ctx = _empty_ctx(hosts)
    with ctx.rule("initial_placement"):
        InitialPlacementRule().execute(ctx, InitialPlacementParams())
    with ctx.rule("hypervisor.subnet_subblocks"):
        HypervisorSubnetSubblocksRule().execute(ctx, HypervisorSubnetSubblocksParams())
    with ctx.rule("router.inner_placement"):
        RouterInnerPlacementRule().execute(ctx, RouterInnerPlacementParams())
    return ctx


def test_protocol_attrs() -> None:
    rule = RouterOuterConnectivityRule()
    assert rule.name == "router.outer_connectivity"
    assert rule.priority == 220
    assert rule.description


def test_applies_to_when_routers_present() -> None:
    rule = RouterOuterConnectivityRule()
    assert rule.applies_to([build_enriched(role="router")]) is True


def test_applies_to_skips_when_no_routers() -> None:
    rule = RouterOuterConnectivityRule()
    assert rule.applies_to([build_enriched(role="server")]) is False


def test_outer_router_links_to_existing_hyp_container() -> None:
    """Multi-subnet router (so NOT moved by inner_placement) → linked to hyp container."""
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
    # sanity: router is NOT inner — it stayed under city (flattened, no role container)
    parent = ctx.parent_of("host:100")
    assert parent is not None
    assert parent.id == "root/Russia/Moscow"
    # sanity: hyp container exists for 10.0.0.0/24
    hyp = ctx.get_node("root/Russia/Moscow/vm/10.0.0.0%2F24")
    assert hyp is not None
    links_before = len(ctx.tree.links)

    RouterOuterConnectivityRule().execute(ctx, RouterOuterConnectivityParams())

    new_links = ctx.tree.links[links_before:]
    # one link to the hyp container, one localnet for orphan subnet 10.0.1.0/24
    hyp_links = [
        link for link in new_links if link.target_id == "root/Russia/Moscow/vm/10.0.0.0%2F24"
    ]
    assert len(hyp_links) == 1
    assert hyp_links[0].source_id == "host:100"
    assert hyp_links[0].label_placement == LabelPlacement.NONE
    assert hyp_links[0].in_metric is None
    assert hyp_links[0].out_metric is None
    assert hyp_links[0].lca_node_id == ""


def test_outer_router_creates_localnet_when_no_hyp() -> None:
    """Router serves a subnet with no hyp container → city-level localnet cloud created."""
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.99.0.0/24"],
    )
    ctx = _setup_with_prior_rules([router])
    links_before = len(ctx.tree.links)

    RouterOuterConnectivityRule().execute(ctx, RouterOuterConnectivityParams())

    cloud_id = "localnet:100:10.99.0.0/24"
    cloud = ctx.get_node(cloud_id)
    assert cloud is not None
    assert cloud.node_type == NodeType.LOCALNET
    assert cloud.label == "localnet\n10.99.0.0/24"
    # cloud sits at the router's parent (city-level container, router is flattened)
    cloud_parent = ctx.parent_of(cloud_id)
    assert cloud_parent is not None
    assert cloud_parent.id == "root/Russia/Moscow"

    new_links = ctx.tree.links[links_before:]
    assert len(new_links) == 1
    link = new_links[0]
    assert link.source_id == "host:100"
    assert link.target_id == cloud_id
    assert link.label_placement == LabelPlacement.LINK_LINE


def test_inner_router_skipped() -> None:
    """A single-subnet router moved by router.inner_placement is INNER and skipped."""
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
    # Sanity: inner_placement moved the router into the subnet sub-container
    parent = ctx.parent_of("host:100")
    assert parent is not None
    assert parent.id == "root/Russia/Moscow/vm/10.0.0.0%2F24"
    links_before = len(ctx.tree.links)

    RouterOuterConnectivityRule().execute(ctx, RouterOuterConnectivityParams())

    new_links = ctx.tree.links[links_before:]
    # No new links and no localnet cloud created for this router.
    assert all(link.source_id != "host:100" for link in new_links)
    assert ctx.get_node("localnet:100:10.0.0.0/24") is None


def test_multi_subnet_router_links_each_hyp_container() -> None:
    """Router serves 2 subnets, both have hyp containers → 2 links to hyp containers."""
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24", "10.0.1.0/24"],
    )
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
    ctx = _setup_with_prior_rules([router, vm_a, vm_b])
    links_before = len(ctx.tree.links)

    RouterOuterConnectivityRule().execute(ctx, RouterOuterConnectivityParams())

    new_links = ctx.tree.links[links_before:]
    targets = {link.target_id for link in new_links if link.source_id == "host:100"}
    assert targets == {
        "root/Russia/Moscow/vm/10.0.0.0%2F24",
        "root/Russia/Moscow/vm/10.0.1.0%2F24",
    }
    # Both router → hyp links carry no label placement.
    for link in new_links:
        assert link.label_placement == LabelPlacement.NONE


def test_mixed_subnets_some_with_hyp_some_orphan() -> None:
    """Mixed subnets: one has a hyp container, one is orphan → 1 hyp link + 1 localnet link."""
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24", "10.0.99.0/24"],
    )
    vm = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_prior_rules([router, vm])
    links_before = len(ctx.tree.links)

    RouterOuterConnectivityRule().execute(ctx, RouterOuterConnectivityParams())

    new_links = ctx.tree.links[links_before:]
    by_target = {link.target_id: link for link in new_links if link.source_id == "host:100"}

    hyp_link = by_target["root/Russia/Moscow/vm/10.0.0.0%2F24"]
    assert hyp_link.label_placement == LabelPlacement.NONE

    cloud_id = "localnet:100:10.0.99.0/24"
    assert ctx.get_node(cloud_id) is not None
    cloud_link = by_target[cloud_id]
    assert cloud_link.label_placement == LabelPlacement.LINK_LINE


def test_multiple_hyp_containers_for_same_subnet_filtered_by_tenant_ancestor() -> None:
    """Two cities both have a 10.0.0.0/24 subnet container; router in Moscow
    must link ONLY to Moscow's hyp container (T4 — overlapping CIDRs across
    tenants must not cross-link)."""
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24", "10.0.1.0/24"],
    )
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
    ctx = _setup_with_prior_rules([router, vm_msk, vm_spb])
    links_before = len(ctx.tree.links)

    RouterOuterConnectivityRule().execute(ctx, RouterOuterConnectivityParams())

    new_links = ctx.tree.links[links_before:]
    targets = sorted(link.target_id for link in new_links if link.source_id == "host:100")
    # Moscow's hyp block is linked; SPb's is NOT (tenant-ancestor filter).
    # Plus 1 orphan localnet for 10.0.1.0/24.
    assert "root/Russia/Moscow/vm/10.0.0.0%2F24" in targets
    assert "root/Russia/SPb/vm/10.0.0.0%2F24" not in targets
    assert "localnet:100:10.0.1.0/24" in targets


def test_localnet_cloud_unique_per_router_and_subnet() -> None:
    """Two distinct routers serving the same orphan subnet → each creates its own localnet."""
    router_a = build_enriched(
        host_id="100",
        technical_name="router-a",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.99.0.0/24"],
    )
    router_b = build_enriched(
        host_id="200",
        technical_name="router-b",
        location="Russia",
        city="SPb",
        role="router",
        networks=["10.99.0.0/24"],
    )
    ctx = _setup_with_prior_rules([router_a, router_b])

    RouterOuterConnectivityRule().execute(ctx, RouterOuterConnectivityParams())

    cloud_a = ctx.get_node("localnet:100:10.99.0.0/24")
    cloud_b = ctx.get_node("localnet:200:10.99.0.0/24")
    assert cloud_a is not None
    assert cloud_b is not None
    assert cloud_a is not cloud_b
    parent_a = ctx.parent_of(cloud_a.id)
    parent_b = ctx.parent_of(cloud_b.id)
    assert parent_a is not None and parent_a.id == "root/Russia/Moscow"
    assert parent_b is not None and parent_b.id == "root/Russia/SPb"


def test_records_active_rule_in_provenance() -> None:
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.99.0.0/24"],
    )
    ctx = _setup_with_prior_rules([router])
    links_before = len(ctx.tree.links)

    rule = RouterOuterConnectivityRule()
    with ctx.rule(rule.name):
        rule.execute(ctx, RouterOuterConnectivityParams())

    new_links = ctx.tree.links[links_before:]
    assert len(new_links) == 1
    assert new_links[0].applied_rules == ["router.outer_connectivity"]

    cloud = ctx.get_node("localnet:100:10.99.0.0/24")
    assert cloud is not None
    assert "router.outer_connectivity" in cloud.metadata.applied_rules


def test_rejects_wrong_params_type() -> None:
    class Wrong(BaseModel):
        pass

    rule = RouterOuterConnectivityRule()
    ctx = _empty_ctx([])
    with pytest.raises(TypeError, match="RouterOuterConnectivityParams"):
        rule.execute(ctx, Wrong())


def test_custom_gateway_role() -> None:
    """A non-default gateway_role drives outer-connectivity links when matched."""
    edge = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="edge",
        networks=["10.0.0.0/24"],
    )
    ctx = _empty_ctx([edge])
    with ctx.rule("initial_placement"):
        InitialPlacementRule().execute(ctx, InitialPlacementParams(gateway_roles=["edge"]))
    links_before = len(ctx.tree.links)

    RouterOuterConnectivityRule().execute(ctx, RouterOuterConnectivityParams(gateway_role="edge"))

    new_links = ctx.tree.links[links_before:]
    assert len(new_links) == 1
    link = new_links[0]
    assert link.source_id == "host:100"
    cloud = ctx.get_node("localnet:100:10.0.0.0/24")
    assert cloud is not None
    assert link.target_id == cloud.id
    assert link.label_placement == LabelPlacement.LINK_LINE


def test_rule_registered_in_registry() -> None:
    from zabbix_automap.topology.rules import RULES

    assert "router.outer_connectivity" in RULES
    assert RULES["router.outer_connectivity"].rule_cls is RouterOuterConnectivityRule


class TestRouterLocalnetKind:
    def test_router_localnet_carries_kind_and_subnet_extra(self) -> None:
        router = build_enriched(
            host_id="100",
            location="Russia",
            city="Moscow",
            role="router",
            networks=["10.0.0.0/24"],
        )
        ctx = _setup_with_prior_rules([router])
        rule = RouterOuterConnectivityRule()
        with ctx.rule(rule.name):
            rule.execute(ctx, RouterOuterConnectivityParams())
        cloud = next(n for n in ctx.find_nodes() if n.metadata.kind == "router_localnet")
        assert cloud.metadata.extra.get("subnet") == "10.0.0.0/24"


class TestInnerRouterDetection:
    def test_label_with_slash_does_not_false_positive(self) -> None:
        """A container labelled 'HA/Pair' must NOT be treated as a subnet sub-block."""
        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("test"):
            ha_pair = ctx.ensure_container("root", "HA/Pair", kind=None)
        router = HierarchyNode(
            id="host:1",
            label="r1",
            node_type=NodeType.GATEWAY,
            metadata=NodeMetadata(),
        )
        ctx.add_node(router, ha_pair.id)
        assert _is_inner_router(ctx, "host:1") is False

    def test_subnet_subblock_ancestor_marks_inner(self) -> None:
        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("test"):
            block = ctx.ensure_container("root", "10.0.0.0/24", kind="subnet_subblock")
        router = HierarchyNode(
            id="host:1",
            label="r1",
            node_type=NodeType.GATEWAY,
            metadata=NodeMetadata(),
        )
        ctx.add_node(router, block.id)
        assert _is_inner_router(ctx, "host:1") is True


class TestOuterConnectivityAncestorFilter:
    def test_overlapping_cidr_two_cities_router_links_only_to_own_city(self) -> None:
        """Two cities each contain a hypervisor block with the same CIDR. A
        router living in city A must link only to city A's hypervisor block."""
        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("setup"):
            city_a = ctx.ensure_container("root", "CityA", kind="city")
            city_b = ctx.ensure_container("root", "CityB", kind="city")
            hyp_a = ctx.ensure_container(city_a.id, "10.0.0.0/24", kind="subnet_subblock")
            hyp_a.metadata.extra["subnet"] = "10.0.0.0/24"
            hyp_b = ctx.ensure_container(city_b.id, "10.0.0.0/24", kind="subnet_subblock")
            hyp_b.metadata.extra["subnet"] = "10.0.0.0/24"

        # Router host node placed under city A.
        router_host = build_enriched(
            host_id="r1",
            role="router",
            networks=["10.0.0.0/24"],
        )
        ctx.hosts.append(router_host)
        router_node = HierarchyNode(
            id="host:r1",
            label="r1",
            node_type=NodeType.GATEWAY,
            metadata=NodeMetadata(host=router_host),
        )
        ctx.add_node(router_node, city_a.id)

        rule = RouterOuterConnectivityRule()
        with ctx.rule(rule.name):
            rule.execute(ctx, RouterOuterConnectivityParams())

        # Exactly one link, ending at hyp_a (city A's hypervisor block).
        links_from_router = [link for link in tree.links if link.source_id == "host:r1"]
        assert len(links_from_router) == 1
        assert links_from_router[0].target_id == hyp_a.id
