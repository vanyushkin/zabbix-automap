from __future__ import annotations

import random
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from zabbix_automap.generator.topology.ip_pool import IpPool

if TYPE_CHECKING:
    from zabbix_automap.generator.factory import ZabbixFactory
    from zabbix_automap.generator.metadata import HostMetadataGenerator


@dataclass
class HypervisorCluster:
    mode: Literal["small", "large", "shared"]
    vms_per_subnet: int = 5
    hypervisor_count: int = 2  # used only in "large" mode
    subnet_count: int = 7  # used only in "shared" mode

    def generate(
        self,
        factory: ZabbixFactory,
        location: str,
        city: str,
        ip_pool: IpPool,
        tag: str,
        gen: HostMetadataGenerator,
    ) -> list[str]:
        # Stable per-city seed: avoids hash() instability across Python runs
        city_salt = sum(ord(c) for c in city)
        rng = random.Random(ip_pool.seed + city_salt)
        if self.mode == "small":
            return self._small(factory, location, city, ip_pool, tag, rng)
        if self.mode == "large":
            return self._large(factory, location, city, ip_pool, tag, rng)
        return self._shared(factory, location, city, ip_pool, tag, rng)

    def _create_hypervisor(
        self,
        factory: ZabbixFactory,
        location: str,
        city: str,
        ip_pool: IpPool,
        tag: str,
        idx: int,
        host_networks: str,
    ) -> str:
        hyp_group_id = factory.ensure_group("Hypervisors")
        city_prefix = city.lower()[:3]
        hostname = f"hyp-{city_prefix}-{idx:02d}"
        return factory.create_host(
            hostname=hostname,
            visible_name=f"Hypervisor {city} {idx:02d}",
            group_ids=[hyp_group_id],
            inventory={
                "location": location,
                "site_city": city,
                "tag": "",
                "type": "hypervisor",
                "host_networks": host_networks,
            },
            macros={},
            tag_prefix=tag,
            ip=ip_pool.next_public_ip(),
        )

    def _create_vm(
        self,
        factory: ZabbixFactory,
        location: str,
        city: str,
        ip_pool: IpPool,
        tag: str,
        subnet: str,
        vm_tag: str,
        vm_label: str,
        use_public_ip: bool,
    ) -> str:
        server_group_id = factory.ensure_group("Servers")
        ip = ip_pool.next_routable_ip() if use_public_ip else ip_pool.next_private_ip(subnet)
        return factory.create_host(
            hostname=vm_label,
            visible_name=vm_label,
            group_ids=[server_group_id],
            inventory={
                "location": location,
                "site_city": city,
                "tag": vm_tag,
                "type": "vm",
                "host_networks": subnet,
            },
            macros={},
            tag_prefix=tag,
            ip=ip,
        )

    def _small(
        self,
        factory: ZabbixFactory,
        location: str,
        city: str,
        ip_pool: IpPool,
        tag: str,
        rng: random.Random,
    ) -> list[str]:
        city_prefix = city.lower()[:3]
        subnet = ip_pool.next_private_subnet()
        hyp_hostname = f"hyp-{city_prefix}-00"
        hyp_id = self._create_hypervisor(factory, location, city, ip_pool, tag, 0, subnet)
        lucky = rng.randrange(self.vms_per_subnet) if self.vms_per_subnet > 0 else -1
        hostids = [hyp_id]
        for i in range(self.vms_per_subnet):
            vm_id = self._create_vm(
                factory,
                location,
                city,
                ip_pool,
                tag,
                subnet=subnet,
                vm_tag=hyp_hostname,
                vm_label=f"vm-{city_prefix}-00-{i:02d}",
                use_public_ip=(i == lucky),
            )
            hostids.append(vm_id)
        return hostids

    def _large(
        self,
        factory: ZabbixFactory,
        location: str,
        city: str,
        ip_pool: IpPool,
        tag: str,
        rng: random.Random,
    ) -> list[str]:
        city_prefix = city.lower()[:3]
        subnet = ip_pool.next_private_subnet()  # shared between both hypervisors
        hostids: list[str] = []
        hyp_hostnames: list[str] = []
        for hyp_idx in range(2):
            hostname = f"hyp-{city_prefix}-{hyp_idx:02d}"
            hyp_hostnames.append(hostname)
            hyp_id = self._create_hypervisor(factory, location, city, ip_pool, tag, hyp_idx, subnet)
            hostids.append(hyp_id)
        lucky = rng.randrange(self.vms_per_subnet) if self.vms_per_subnet > 0 else -1
        for i in range(self.vms_per_subnet):
            hyp_name = hyp_hostnames[i % 2]
            vm_id = self._create_vm(
                factory,
                location,
                city,
                ip_pool,
                tag,
                subnet=subnet,
                vm_tag=hyp_name,
                vm_label=f"vm-{city_prefix}-00-{i:02d}",
                use_public_ip=(i == lucky),
            )
            hostids.append(vm_id)
        return hostids

    def _shared(
        self,
        factory: ZabbixFactory,
        location: str,
        city: str,
        ip_pool: IpPool,
        tag: str,
        rng: random.Random,
    ) -> list[str]:
        city_prefix = city.lower()[:3]
        subnets = [ip_pool.next_private_subnet() for _ in range(self.subnet_count)]
        hyp_hostname = f"hyp-{city_prefix}-00"
        hyp_id = self._create_hypervisor(
            factory, location, city, ip_pool, tag, 0, ",".join(subnets)
        )
        hostids = [hyp_id]
        lucky_subnet = rng.randrange(self.subnet_count) if self.subnet_count > 0 else -1
        lucky_vm = rng.randrange(self.vms_per_subnet) if self.vms_per_subnet > 0 else -1
        for subnet_idx, subnet in enumerate(subnets):
            for vm_idx in range(self.vms_per_subnet):
                is_lucky = subnet_idx == lucky_subnet and vm_idx == lucky_vm
                vm_id = self._create_vm(
                    factory,
                    location,
                    city,
                    ip_pool,
                    tag,
                    subnet=subnet,
                    vm_tag=f"{hyp_hostname}/{subnet_idx}",
                    vm_label=f"vm-{city_prefix}-{subnet_idx:02d}-{vm_idx:02d}",
                    use_public_ip=is_lucky,
                )
                hostids.append(vm_id)
        return hostids
