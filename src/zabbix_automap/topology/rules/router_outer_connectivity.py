"""router.outer_connectivity — link non-inner routers to served subnets.

For every gateway that has NOT been moved into a subnet sub-container by
``router.inner_placement`` (i.e. its ancestry contains no container with
``metadata.kind == "subnet_subblock"``), this rule wires a link for each
subnet the router serves:

- if a hypervisor sub-container labelled with that exact CIDR exists, link the
  router directly to that container with ``LabelPlacement.NONE`` (the link is
  purely structural — speed labels live elsewhere);
- otherwise, materialise a fresh per-router city-level localnet cloud
  (``NodeType.LOCALNET``) under the router's parent and link the router to it
  with ``LabelPlacement.LINK_LINE`` so throughput labels can ride the link.

Replaces the outer-router branch of the legacy ``builder/graph.py`` (lines
247-300). Per-link metrics and ``lca_node_id`` are intentionally left empty
here; ``TopologyEngine.finalize_links`` resolves them after all rules run.
"""

from __future__ import annotations

from pydantic import BaseModel

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    LabelPlacement,
    NodeMetadata,
    NodeType,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.base import coerce_params


class RouterOuterConnectivityParams(BaseModel):
    """YAML-configurable knobs for the router.outer_connectivity rule."""

    gateway_role: str = "router"


def _is_inner_router(ctx: TopologyContext, router_node_id: str) -> bool:
    """A router is 'inner' iff some ancestor container has kind='subnet_subblock'."""
    parent = ctx.parent_of(router_node_id)
    while parent is not None and parent.id != "root":
        if parent.metadata.kind == "subnet_subblock":
            return True
        parent = ctx.parent_of(parent.id)
    return False


class RouterOuterConnectivityRule:
    """Link outer routers to each subnet they serve (hyp container or localnet)."""

    name: str = "router.outer_connectivity"
    priority: int = 220
    description: str = (
        "Link non-inner routers to each subnet they serve, either to the "
        "subnet's hypervisor container or to a fresh city-level localnet cloud"
    )

    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        cfg = RouterOuterConnectivityParams()
        return any(h.role is not None and h.role.value == cfg.gateway_role for h in hosts)

    def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
        cfg = coerce_params(params, RouterOuterConnectivityParams, self.name)

        for router in ctx.hosts:
            if router.role is None or router.role.value != cfg.gateway_role:
                continue
            router_node_id = f"host:{router.raw.host_id}"
            if ctx.get_node(router_node_id) is None:
                continue
            if _is_inner_router(ctx, router_node_id):
                continue

            for subnet in router.networks.value:
                # ``s=subnet`` default-arg captures the loop value at lambda-creation
                # time so each iteration filters on its own subnet (avoids late-binding).
                def _matches_subnet(node: HierarchyNode, s: str = subnet) -> bool:
                    return node.label == s

                hyp_containers = ctx.find_nodes(
                    node_type=NodeType.CONTAINER,
                    predicate=_matches_subnet,
                )
                if hyp_containers:
                    for hyp in hyp_containers:
                        ctx.add_link(
                            source_id=router_node_id,
                            target_id=hyp.id,
                            label_placement=LabelPlacement.NONE,
                        )
                    continue

                parent = ctx.parent_of(router_node_id)
                if parent is None:
                    continue
                cloud_id = f"localnet:{router.raw.host_id}:{subnet}"
                if ctx.get_node(cloud_id) is None:
                    cloud = HierarchyNode(
                        id=cloud_id,
                        label=f"localnet\n{subnet}",
                        node_type=NodeType.LOCALNET,
                        metadata=NodeMetadata(
                            kind="router_localnet",
                            extra={"subnet": subnet},
                        ),
                    )
                    ctx.add_node(cloud, parent.id)
                ctx.add_link(
                    source_id=router_node_id,
                    target_id=cloud_id,
                    label_placement=LabelPlacement.LINK_LINE,
                )
