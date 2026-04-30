from __future__ import annotations

import random

from zabbix_automap.config.schema import HypervisorMode
from zabbix_automap.generator.metrics.template_manager import TemplateManager
from zabbix_automap.generator.presets.base import Preset
from zabbix_automap.generator.topology.base import GenerateContext
from zabbix_automap.generator.topology.hypervisor_cluster import HypervisorCluster
from zabbix_automap.generator.topology.ip_pool import IpPool
from zabbix_automap.generator.topology.router import RouterNode
from zabbix_automap.generator.topology.server_group import ServerGroup

_TOPOLOGY: list[tuple[str, str]] = [
    ("Russia", "Moscow"),
    ("Russia", "SPb"),
    ("Germany", "Frankfurt"),
]

# Round-robin peer ring: Moscow→SPb→Frankfurt→Moscow
_PEERS: dict[str, str] = {
    "Moscow": "SPb",
    "SPb": "Frankfurt",
    "Frankfurt": "Moscow",
}

_MODES: list[HypervisorMode] = ["small", "large", "shared"]


class NetworkPresetBuilder(Preset):
    def generate(self, host_count: int, tag_prefix: str) -> list[str]:
        seed = self._gen.seed or 0
        rng = random.Random(seed)

        # Assign one mode per city, ensuring all three modes appear
        modes = list(_MODES)
        rng.shuffle(modes)
        city_modes: dict[str, HypervisorMode] = {
            city: modes[i] for i, (_, city) in enumerate(_TOPOLOGY)
        }

        # Pre-compute router hostnames so we can wire peer ring without a second API pass
        router_hostnames: dict[str, str] = {
            city: f"router-{city.lower()[:3]}-00" for _, city in _TOPOLOGY
        }

        # Scale parameters from host_count
        vms_per_subnet = max(2, min(10, host_count // 10))
        server_count = max(1, host_count // 15)

        # Import synthetic templates once; propagate IDs to all city contexts
        template_mgr = TemplateManager(self._factory.zapi)
        template_ids = template_mgr.ensure_templates()

        ip_pool = IpPool(seed=seed)
        hostids: list[str] = []

        for location, city in _TOPOLOGY:
            mode = city_modes[city]
            peer_hostname = router_hostnames[_PEERS[city]]
            subnet_count = rng.randint(5, 10) if mode == "shared" else 7

            blocks: list[RouterNode | HypervisorCluster | ServerGroup] = [
                RouterNode(peer_names=[peer_hostname]),
                HypervisorCluster(
                    mode=mode,
                    vms_per_subnet=vms_per_subnet,
                    subnet_count=subnet_count,
                ),
                ServerGroup(count=server_count),
            ]

            ctx = GenerateContext(
                factory=self._factory,
                location=location,
                city=city,
                ip_pool=ip_pool,
                tag=tag_prefix,
                gen=self._gen,
                template_ids=template_ids,
            )
            for block in blocks:
                hostids.extend(block.generate(ctx))

        return hostids
