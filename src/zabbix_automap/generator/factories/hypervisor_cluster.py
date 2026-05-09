"""HypervisorClusterFactory — third concrete PrimitiveFactory.

Replaces ``generator/topology/hypervisor_cluster.py:HypervisorCluster``.
Consumes a ``HypervisorClusterPrimitive`` and creates a hypervisor + VMs in
one of three structurally-different ways depending on ``primitive.mode``:

* ``small``  — 1 hypervisor + ``vms_per_subnet`` VMs on one subnet.
* ``large``  — 2 hypervisors, each with their own subnet, VMs split between.
* ``shared`` — 1 hypervisor + (vms_per_subnet × subnet_count) VMs across
  multiple subnets.

Honors ``primitive.claimed_by`` for shared infra: the hypervisor host gets a
multi-valued ``client`` tag (one entry per claimant) and VMs are distributed
across claimants by ``unit_count``. ``internet_facing_vms`` stamps
``automap.internet_facing=true`` on the first N VMs (deterministic for v1).
"""

from __future__ import annotations

from dataclasses import dataclass

from zabbix_automap.contracts import (
    ClientClaim,
    HypervisorClusterPrimitive,
    TopologyPrimitive,
)
from zabbix_automap.generator.factories.base import (
    CreatedHost,
    GeneratorContext,
)


def _city_prefix(city: str) -> str:
    """First three lowercase letters of the city name (hostname-safe slug)."""
    return city.lower()[:3]


def _subnet_for(idx: int) -> str:
    """Deterministic subnet placeholder; real allocator is deferred to v2."""
    return f"10.0.{idx}.0/24"


@dataclass
class _VMSpec:
    """Internal description of a VM to be created."""

    hostname: str
    subnet: str
    subnet_idx: int
    vm_idx: int
    parent_hyp_hostname: str


class HypervisorClusterFactory:
    """Generator-side factory for ``HypervisorClusterPrimitive``."""

    primitive_type: type[TopologyPrimitive] = HypervisorClusterPrimitive

    def generate(self, ctx: GeneratorContext, primitive: TopologyPrimitive) -> list[CreatedHost]:
        """Create a hypervisor cluster (1-2 hypervisors + VMs) per primitive.mode."""
        if not isinstance(primitive, HypervisorClusterPrimitive):
            raise TypeError(
                "HypervisorClusterFactory expected HypervisorClusterPrimitive, "
                f"got {type(primitive).__name__}"
            )

        if primitive.mode == "small":
            return self._gen_small(ctx, primitive)
        if primitive.mode == "large":
            return self._gen_large(ctx, primitive)
        return self._gen_shared(ctx, primitive)

    # ----- mode dispatchers -----------------------------------------------------

    def _gen_small(
        self, ctx: GeneratorContext, primitive: HypervisorClusterPrimitive
    ) -> list[CreatedHost]:
        city3 = _city_prefix(ctx.city)
        subnet = _subnet_for(0)
        hyp_hostname = f"hyp-{city3}-00"

        vm_specs = [
            _VMSpec(
                hostname=f"vm-{city3}-00-{i:02d}",
                subnet=subnet,
                subnet_idx=0,
                vm_idx=i,
                parent_hyp_hostname=hyp_hostname,
            )
            for i in range(primitive.vms_per_subnet)
        ]

        results: list[CreatedHost] = []
        results.append(self._create_hypervisor(ctx, primitive, 0, [subnet]))
        results.extend(self._create_all_vms(ctx, primitive, vm_specs))
        return results

    def _gen_large(
        self, ctx: GeneratorContext, primitive: HypervisorClusterPrimitive
    ) -> list[CreatedHost]:
        city3 = _city_prefix(ctx.city)
        subnets = [_subnet_for(0), _subnet_for(1)]
        hyp_hostnames = [f"hyp-{city3}-{i:02d}" for i in range(2)]

        # Distribute VMs: extra goes to the first hyp on odd counts.
        first_count = (primitive.vms_per_subnet + 1) // 2
        second_count = primitive.vms_per_subnet // 2

        vm_specs: list[_VMSpec] = []
        for i in range(first_count):
            vm_specs.append(
                _VMSpec(
                    hostname=f"vm-{city3}-00-{i:02d}",
                    subnet=subnets[0],
                    subnet_idx=0,
                    vm_idx=i,
                    parent_hyp_hostname=hyp_hostnames[0],
                )
            )
        for i in range(second_count):
            vm_specs.append(
                _VMSpec(
                    hostname=f"vm-{city3}-01-{i:02d}",
                    subnet=subnets[1],
                    subnet_idx=1,
                    vm_idx=i,
                    parent_hyp_hostname=hyp_hostnames[1],
                )
            )

        results: list[CreatedHost] = []
        for hyp_idx in range(2):
            results.append(self._create_hypervisor(ctx, primitive, hyp_idx, [subnets[hyp_idx]]))
        results.extend(self._create_all_vms(ctx, primitive, vm_specs))
        return results

    def _gen_shared(
        self, ctx: GeneratorContext, primitive: HypervisorClusterPrimitive
    ) -> list[CreatedHost]:
        city3 = _city_prefix(ctx.city)
        subnets = [_subnet_for(i) for i in range(primitive.subnet_count)]
        hyp_hostname = f"hyp-{city3}-00"

        vm_specs: list[_VMSpec] = []
        for subnet_idx, subnet in enumerate(subnets):
            for vm_idx in range(primitive.vms_per_subnet):
                vm_specs.append(
                    _VMSpec(
                        hostname=f"vm-{city3}-{subnet_idx:02d}-{vm_idx:02d}",
                        subnet=subnet,
                        subnet_idx=subnet_idx,
                        vm_idx=vm_idx,
                        parent_hyp_hostname=hyp_hostname,
                    )
                )

        results: list[CreatedHost] = []
        results.append(self._create_hypervisor(ctx, primitive, 0, subnets))
        results.extend(self._create_all_vms(ctx, primitive, vm_specs))
        return results

    # ----- shared host helpers --------------------------------------------------

    def _create_hypervisor(
        self,
        ctx: GeneratorContext,
        primitive: HypervisorClusterPrimitive,
        idx: int,
        subnets: list[str],
    ) -> CreatedHost:
        city3 = _city_prefix(ctx.city)
        hostname = f"hyp-{city3}-{idx:02d}"
        inventory = {
            "type": "hypervisor",
            "location": ctx.location,
            "site_city": ctx.city,
            "host_networks": ",".join(subnets),
        }
        macros = {"{$LINK_IF}": "eth0", "{$LINK_LAN_IF}": "eth1", "{$AUTOMAP_HOST_IF}": "eth0"}
        tags: dict[str, list[str]] = {
            "automap.primitive": ["hypervisor"],
            "automap.cluster_id": [hostname],
        }
        clients_for_hyp = self._hyp_client_tag(ctx, primitive)
        if clients_for_hyp:
            tags["client"] = clients_for_hyp

        group_id = ctx.writer.ensure_group("Hypervisors")
        host_id = ctx.writer.create_host(
            hostname=hostname,
            visible_name=hostname,
            group_ids=[group_id],
            inventory=inventory,
            macros=macros,
            tag_prefix=ctx.tag_prefix,
            ip=f"203.0.113.{50 + idx}",
            template_ids=ctx.template_ids_for("linux"),
            tags=tags,
        )
        return CreatedHost(host_id=host_id, technical_name=hostname)

    def _create_all_vms(
        self,
        ctx: GeneratorContext,
        primitive: HypervisorClusterPrimitive,
        specs: list[_VMSpec],
    ) -> list[CreatedHost]:
        # Resolve per-VM client assignments once for the whole batch.
        per_vm_clients = self._distribute_vms_to_clients(ctx, primitive, len(specs))
        group_id = ctx.writer.ensure_group("Servers")
        results: list[CreatedHost] = []
        for i, spec in enumerate(specs):
            results.append(
                self._create_vm(
                    ctx=ctx,
                    primitive=primitive,
                    spec=spec,
                    sequence_idx=i,
                    client_for_vm=per_vm_clients[i],
                    group_id=group_id,
                )
            )
        return results

    def _create_vm(
        self,
        *,
        ctx: GeneratorContext,
        primitive: HypervisorClusterPrimitive,
        spec: _VMSpec,
        sequence_idx: int,
        client_for_vm: str | None,
        group_id: str,
    ) -> CreatedHost:
        inventory = {
            "type": "vm",
            "location": ctx.location,
            "site_city": ctx.city,
            "host_networks": spec.subnet,
        }
        macros = {"{$LINK_IF}": "eth0", "{$AUTOMAP_HOST_IF}": "eth0"}
        tags: dict[str, list[str]] = {
            "automap.primitive": ["vm"],
            "automap.parent_cluster": [spec.parent_hyp_hostname],
        }
        if client_for_vm is not None:
            tags["client"] = [client_for_vm]
        if sequence_idx < primitive.internet_facing_vms:
            tags["automap.internet_facing"] = ["true"]

        ip = f"10.0.{spec.subnet_idx}.{spec.vm_idx + 10}"
        host_id = ctx.writer.create_host(
            hostname=spec.hostname,
            visible_name=spec.hostname,
            group_ids=[group_id],
            inventory=inventory,
            macros=macros,
            tag_prefix=ctx.tag_prefix,
            ip=ip,
            template_ids=ctx.template_ids_for("linux"),
            tags=tags,
        )
        return CreatedHost(host_id=host_id, technical_name=spec.hostname)

    # ----- client-tag distribution ---------------------------------------------

    def _hyp_client_tag(
        self, ctx: GeneratorContext, primitive: HypervisorClusterPrimitive
    ) -> list[str]:
        """Compute the hypervisor's ``client`` tag values.

        With ``claimed_by`` set, return every claimant in order (multi-valued).
        Otherwise fall back to ``ctx.client`` (single-valued) or no tag.
        """
        if primitive.claimed_by:
            return [claim.client for claim in primitive.claimed_by]
        if ctx.client is not None:
            return [ctx.client]
        return []

    def _distribute_vms_to_clients(
        self,
        ctx: GeneratorContext,
        primitive: HypervisorClusterPrimitive,
        total_vms: int,
    ) -> list[str | None]:
        """Resolve the ``client`` tag value for each VM in iteration order.

        ``claimed_by`` overrides ``ctx.client``: VMs are consumed from claims
        in order until each claim's ``unit_count`` is exhausted, then move on.
        Without claims, every VM gets ``ctx.client`` (or None).
        """
        if primitive.claimed_by:
            return self._consume_claims(primitive.claimed_by, total_vms)
        return [ctx.client] * total_vms

    def _consume_claims(self, claims: list[ClientClaim], total_vms: int) -> list[str | None]:
        result: list[str | None] = []
        claim_iter = iter(claims)
        current: ClientClaim | None = next(claim_iter, None)
        remaining = current.unit_count if current and current.unit_count else 0
        for _ in range(total_vms):
            while current is not None and remaining <= 0:
                current = next(claim_iter, None)
                remaining = current.unit_count if current and current.unit_count else 0
            if current is None:
                result.append(None)
            else:
                result.append(current.client)
                remaining -= 1
        return result
