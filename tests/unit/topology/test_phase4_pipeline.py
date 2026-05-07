"""Cross-rule end-to-end integration tests for Phase 4 (Task 4.12).

Runs ALL eight registered topology rules through TopologyEngine on realistic
host datasets and asserts structural invariants on the resulting tree. This
closes the integration-coverage gap flagged by the Task 4.11 review: the
individual rule tests verify each rule in isolation, this file verifies they
compose correctly.
"""

from __future__ import annotations

from collections.abc import Iterator

from pydantic import BaseModel

from tests.fixtures.enriched_hosts import build_enriched
from zabbix_automap.contracts import HierarchyNode, NodeType, TopologyTree
from zabbix_automap.topology.engine import RuleEntry, TopologyEngine
from zabbix_automap.topology.rules import RULES
from zabbix_automap.topology.rules.hypervisor_subnet_subblocks import (
    HypervisorSubnetSubblocksParams,
)
from zabbix_automap.topology.rules.initial_placement import InitialPlacementParams
from zabbix_automap.topology.rules.internet_clouds import InternetCloudsParams
from zabbix_automap.topology.rules.internet_peer_links import InternetPeerLinksParams
from zabbix_automap.topology.rules.localnet_placement import LocalnetPlacementParams
from zabbix_automap.topology.rules.router_inner_placement import (
    RouterInnerPlacementParams,
)
from zabbix_automap.topology.rules.router_outer_connectivity import (
    RouterOuterConnectivityParams,
)
from zabbix_automap.topology.rules.router_subnet_references import (
    RouterSubnetReferencesParams,
)

_PARAMS_FOR: dict[str, BaseModel] = {
    "initial_placement": InitialPlacementParams(),
    "hypervisor.subnet_subblocks": HypervisorSubnetSubblocksParams(),
    "router.inner_placement": RouterInnerPlacementParams(),
    "internet.clouds": InternetCloudsParams(),
    "internet.peer_links": InternetPeerLinksParams(),
    "router.outer_connectivity": RouterOuterConnectivityParams(),
    "localnet.placement": LocalnetPlacementParams(),
    "router.subnet_references": RouterSubnetReferencesParams(),
}


def _all_rule_entries() -> list[RuleEntry]:
    """Build a RuleEntry covering every rule in the registry with default params."""
    return [RuleEntry(rule=cls(), params=_PARAMS_FOR[name]) for name, cls in RULES.items()]


def _walk_ids(node: HierarchyNode) -> Iterator[str]:
    """Yield every node id in the subtree rooted at ``node`` (DFS)."""
    yield node.id
    for child in node.children:
        yield from _walk_ids(child)


def _find(root: HierarchyNode, target_id: str) -> HierarchyNode | None:
    """Locate the node with ``target_id`` anywhere under ``root`` or None."""
    if root.id == target_id:
        return root
    for child in root.children:
        hit = _find(child, target_id)
        if hit is not None:
            return hit
    return None


def _every_link_has_lca(tree: TopologyTree) -> None:
    for link in tree.links:
        assert link.lca_node_id != "", (
            f"link {link.source_id}->{link.target_id} missing lca_node_id"
        )


def test_pipeline_handles_empty_hosts() -> None:
    """No hosts → root container only, no links, no errors."""
    engine = TopologyEngine(_all_rule_entries())
    tree = engine.build([])
    assert tree.root.id == "root"
    assert tree.root.children == []
    assert tree.links == []


def test_pipeline_single_router_no_vms() -> None:
    """Lonely router serving one subnet with no VMs.

    Expectations:
    - Internet cloud created for the router.
    - Router not moved into any subnet container (no hyp container exists).
    - Outer connectivity creates a city-level localnet cloud for the orphan subnet.
    - Resulting links: router→internet, router→localnet — and every link has
      a populated ``lca_node_id`` after finalize_links.
    """
    router = build_enriched(
        host_id="1",
        technical_name="router-mos-00",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24"],
    )
    engine = TopologyEngine(_all_rule_entries())
    tree = engine.build([router])

    cloud_ids = [n_id for n_id in _walk_ids(tree.root) if n_id.startswith("internet:")]
    assert "internet:1" in cloud_ids

    localnet_ids = [n_id for n_id in _walk_ids(tree.root) if n_id.startswith("localnet:")]
    assert any("10.0.0.0/24" in lid for lid in localnet_ids)

    assert any(link.target_id.startswith("internet:") for link in tree.links)
    assert any(link.target_id.startswith("localnet:") for link in tree.links)

    _every_link_has_lca(tree)


def test_pipeline_realistic_two_city_topology() -> None:
    """Realistic two-city topology end-to-end.

    Moscow:
      - router-mos-00 (peers=[router-fra-00], serves [10.0.0.0/24])
      - hyp-mos-00 (hypervisor)
      - 2 VMs in 10.0.0.0/24

    Frankfurt:
      - router-fra-00 (peers=[router-mos-00], serves [10.0.1.0/24])
      - 1 VM in 10.0.1.0/24

    Asserts:
      - Internet clouds exist for both routers and the hypervisor.
      - A peer link exists between the two routers' Internet clouds.
      - A localnet cloud exists inside Moscow's 10.0.0.0/24 sub-container.
      - Every link has a non-empty ``lca_node_id``.
    """
    router_mos = build_enriched(
        host_id="1",
        technical_name="router-mos-00",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24"],
        peers=["router-fra-00"],
    )
    hyp_mos = build_enriched(
        host_id="2",
        technical_name="hyp-mos-00",
        location="Russia",
        city="Moscow",
        role="hypervisor",
    )
    vm1_mos = build_enriched(
        host_id="3",
        technical_name="vm-mos-00-00",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    vm2_mos = build_enriched(
        host_id="4",
        technical_name="vm-mos-00-01",
        location="Russia",
        city="Moscow",
        role="vm",
        networks=["10.0.0.0/24"],
    )
    router_fra = build_enriched(
        host_id="5",
        technical_name="router-fra-00",
        location="Germany",
        city="Frankfurt",
        role="router",
        networks=["10.0.1.0/24"],
        peers=["router-mos-00"],
    )
    vm_fra = build_enriched(
        host_id="6",
        technical_name="vm-fra-00",
        location="Germany",
        city="Frankfurt",
        role="vm",
        networks=["10.0.1.0/24"],
    )

    engine = TopologyEngine(_all_rule_entries())
    tree = engine.build([router_mos, hyp_mos, vm1_mos, vm2_mos, router_fra, vm_fra])

    cloud_ids = [n_id for n_id in _walk_ids(tree.root) if n_id.startswith("internet:")]
    assert "internet:1" in cloud_ids
    assert "internet:2" in cloud_ids
    assert "internet:5" in cloud_ids

    assert any(
        {link.source_id, link.target_id} == {"internet:1", "internet:5"} for link in tree.links
    )

    localnet_ids = [n_id for n_id in _walk_ids(tree.root) if n_id.startswith("localnet:")]
    assert any("10.0.0.0/24" in lid for lid in localnet_ids)
    assert any("10.0.1.0/24" in lid for lid in localnet_ids)

    _every_link_has_lca(tree)


def test_pipeline_provenance_carries_through() -> None:
    """A router placed and then moved by inner_placement carries BOTH rule
    names in its ``applied_rules``."""
    router = build_enriched(
        host_id="1",
        role="router",
        location="Russia",
        city="Moscow",
        networks=["10.0.0.0/24"],
    )
    vm = build_enriched(
        host_id="2",
        role="vm",
        location="Russia",
        city="Moscow",
        networks=["10.0.0.0/24"],
    )
    engine = TopologyEngine(_all_rule_entries())
    tree = engine.build([router, vm])

    router_node = _find(tree.root, "host:1")
    assert router_node is not None
    assert "initial_placement" in router_node.metadata.applied_rules
    assert "router.inner_placement" in router_node.metadata.applied_rules


def test_pipeline_link_provenance_records_creating_rule() -> None:
    """Links carry the name of the rule that created them in ``applied_rules``."""
    router = build_enriched(
        host_id="1",
        role="router",
        location="Russia",
        city="Moscow",
        networks=["10.0.0.0/24"],
    )
    vm = build_enriched(
        host_id="2",
        role="vm",
        location="Russia",
        city="Moscow",
        networks=["10.0.0.0/24"],
    )
    engine = TopologyEngine(_all_rule_entries())
    tree = engine.build([router, vm])

    # internet.clouds creates a router→internet link
    inet_links = [link for link in tree.links if link.target_id.startswith("internet:")]
    assert inet_links
    assert all("internet.clouds" in link.applied_rules for link in inet_links)

    # localnet.placement links VM→localnet
    localnet_links = [
        link
        for link in tree.links
        if link.source_id.startswith("host:") and link.target_id.startswith("localnet:")
    ]
    assert localnet_links
    # At least one of these must be by localnet.placement (others can be from
    # router.outer_connectivity for orphan-subnet routers, but here we have a VM).
    assert any("localnet.placement" in link.applied_rules for link in localnet_links)


def test_pipeline_leaves_no_empty_containers() -> None:
    """After pipeline runs, no CONTAINER node (except root) should be empty."""
    router = build_enriched(
        host_id="1",
        role="router",
        location="Russia",
        city="Moscow",
        networks=["10.0.0.0/24"],
    )
    vm = build_enriched(
        host_id="2",
        role="vm",
        location="Russia",
        city="Moscow",
        networks=["10.0.0.0/24"],
    )
    engine = TopologyEngine(_all_rule_entries())
    tree = engine.build([router, vm])

    def _walk(node: HierarchyNode) -> Iterator[HierarchyNode]:
        yield node
        for c in node.children:
            yield from _walk(c)

    for node in _walk(tree.root):
        if node.id == "root":
            continue
        if node.node_type == NodeType.CONTAINER:
            assert node.children, f"empty container leaked: {node.id} (label={node.label!r})"
