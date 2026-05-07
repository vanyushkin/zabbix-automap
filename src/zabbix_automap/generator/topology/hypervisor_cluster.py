from __future__ import annotations

import random
from dataclasses import dataclass

from zabbix_automap.config.schema import HypervisorMode
from zabbix_automap.generator.topology.base import GenerateContext


@dataclass
class HypervisorCluster:
    mode: HypervisorMode
    vms_per_subnet: int = 5
    hypervisor_count: int = 2
    subnet_count: int = 7

    def generate(self, ctx: GenerateContext) -> list[str]:
        city_salt = sum(ord(c) for c in ctx.city)
        rng = random.Random(ctx.ip_pool.seed + city_salt)
        if self.mode == "small":
            return self._small(ctx, rng)
        if self.mode == "large":
            return self._large(ctx, rng)
        return self._shared(ctx, rng)

    def _create_hypervisor(
        self,
        ctx: GenerateContext,
        idx: int,
        host_networks: str,
    ) -> str:
        hyp_group_id = ctx.factory.ensure_group("Hypervisors")
        city_prefix = ctx.city.lower()[:3]
        hostname = f"hyp-{city_prefix}-{idx:02d}"
        os = ctx.gen.os_type(hostname)
        tmpl_id = ctx.template_ids.get(os)
        return ctx.factory.create_host(
            hostname=hostname,
            visible_name=hostname,
            group_ids=[hyp_group_id],
            inventory={
                "location": ctx.location,
                "site_city": ctx.city,
                "tag": "",
                "type": "hypervisor",
                "host_networks": host_networks,
                "os": "Linux" if os == "linux" else "Windows",
            },
            macros={"{$LINK_IF}": "eth0"},
            tag_prefix=ctx.tag,
            ip=ctx.ip_pool.next_public_ip(),
            template_ids=[tmpl_id] if tmpl_id else [],
        )

    def _create_vm(
        self,
        ctx: GenerateContext,
        subnet: str,
        vm_tag: str,
        vm_label: str,
        internet_facing: bool = False,
    ) -> str:
        server_group_id = ctx.factory.ensure_group("Servers")
        os = ctx.gen.os_type(vm_label)
        tmpl_id = ctx.template_ids.get(os)
        ip = ctx.ip_pool.next_private_ip(subnet)
        inventory: dict[str, str] = {
            "location": ctx.location,
            "site_city": ctx.city,
            "tag": vm_tag,
            "alias": subnet,  # 4th grouping level → subnet block inside hyp container
            "type": "vm",
            "host_networks": subnet,
            "os": "Linux" if os == "linux" else "Windows",
        }
        if internet_facing:
            inventory["deployment_status"] = "internet_facing"
        return ctx.factory.create_host(
            hostname=vm_label,
            visible_name=vm_label,
            group_ids=[server_group_id],
            inventory=inventory,
            macros={"{$LINK_IF}": "eth0"},
            tag_prefix=ctx.tag,
            ip=ip,
            template_ids=[tmpl_id] if tmpl_id else [],
        )

    def _small(self, ctx: GenerateContext, rng: random.Random) -> list[str]:
        city_prefix = ctx.city.lower()[:3]
        subnet = ctx.ip_pool.next_private_subnet()
        hyp_hostname = f"hyp-{city_prefix}-00"
        hyp_id = self._create_hypervisor(ctx, 0, subnet)
        lucky = rng.randrange(self.vms_per_subnet) if self.vms_per_subnet > 0 else -1
        hostids = [hyp_id]
        for i in range(self.vms_per_subnet):
            vm_id = self._create_vm(
                ctx,
                subnet=subnet,
                vm_tag=hyp_hostname,
                vm_label=f"vm-{city_prefix}-00-{i:02d}",
                internet_facing=(i == lucky),
            )
            hostids.append(vm_id)
        return hostids

    def _large(self, ctx: GenerateContext, rng: random.Random) -> list[str]:
        city_prefix = ctx.city.lower()[:3]
        hostids: list[str] = []
        hyp_hostnames: list[str] = []
        subnets: list[str] = []
        for hyp_idx in range(2):
            subnet = ctx.ip_pool.next_private_subnet()
            subnets.append(subnet)
            hyp_hostnames.append(f"hyp-{city_prefix}-{hyp_idx:02d}")
            hyp_id = self._create_hypervisor(ctx, hyp_idx, subnet)
            hostids.append(hyp_id)
        lucky = rng.randrange(self.vms_per_subnet) if self.vms_per_subnet > 0 else -1
        for i in range(self.vms_per_subnet):
            hyp_idx = i % 2
            vm_id = self._create_vm(
                ctx,
                subnet=subnets[hyp_idx],
                vm_tag=hyp_hostnames[hyp_idx],
                vm_label=f"vm-{city_prefix}-00-{i:02d}",
                internet_facing=(i == lucky),
            )
            hostids.append(vm_id)
        return hostids

    def _shared(self, ctx: GenerateContext, rng: random.Random) -> list[str]:
        city_prefix = ctx.city.lower()[:3]
        subnets = [ctx.ip_pool.next_private_subnet() for _ in range(self.subnet_count)]
        hyp_hostname = f"hyp-{city_prefix}-00"
        hyp_id = self._create_hypervisor(ctx, 0, ",".join(subnets))
        hostids = [hyp_id]
        lucky_subnet = rng.randrange(self.subnet_count) if self.subnet_count > 0 else -1
        lucky_vm = rng.randrange(self.vms_per_subnet) if self.vms_per_subnet > 0 else -1
        for subnet_idx, subnet in enumerate(subnets):
            for vm_idx in range(self.vms_per_subnet):
                internet_facing = subnet_idx == lucky_subnet and vm_idx == lucky_vm
                vm_id = self._create_vm(
                    ctx,
                    subnet=subnet,
                    vm_tag=f"{hyp_hostname}/{subnet_idx}",
                    vm_label=f"vm-{city_prefix}-{subnet_idx:02d}-{vm_idx:02d}",
                    internet_facing=internet_facing,
                )
                hostids.append(vm_id)
        return hostids
