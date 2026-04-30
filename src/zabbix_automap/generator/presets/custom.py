from __future__ import annotations

import logging

from zabbix_automap.config.schema import (
    BlockConfig,
    CityConfig,
    GeneratorConfig,
    HypervisorBlockConfig,
    RouterBlockConfig,
)
from zabbix_automap.generator.factory import ZabbixFactory
from zabbix_automap.generator.metadata import HostMetadataGenerator
from zabbix_automap.generator.metrics.template_manager import TemplateManager
from zabbix_automap.generator.presets.base import Preset
from zabbix_automap.generator.topology.base import GenerateContext, TopologyBlock
from zabbix_automap.generator.topology.hypervisor_cluster import HypervisorCluster
from zabbix_automap.generator.topology.ip_pool import IpPool
from zabbix_automap.generator.topology.router import RouterNode
from zabbix_automap.generator.topology.server_group import ServerGroup

logger = logging.getLogger(__name__)


class CustomPresetBuilder(Preset):
    def __init__(
        self,
        factory: ZabbixFactory,
        gen: HostMetadataGenerator,
        generator_cfg: GeneratorConfig,
    ) -> None:
        super().__init__(factory, gen)
        self._topology: list[CityConfig] = generator_cfg.topology or []

    def generate(self, host_count: int, tag_prefix: str) -> list[str]:
        if host_count:
            logger.debug("host_count=%d ignored for custom preset", host_count)
        seed = self._gen.seed or 0
        template_ids = TemplateManager(self._factory.zapi).ensure_templates()
        ip_pool = IpPool(seed=seed)
        city_lookup = {c.city: f"router-{c.city.lower()[:3]}-00" for c in self._topology}
        hostids: list[str] = []
        for city_cfg in self._topology:
            ctx = GenerateContext(
                factory=self._factory,
                location=city_cfg.location,
                city=city_cfg.city,
                ip_pool=ip_pool,
                tag=tag_prefix,
                gen=self._gen,
                template_ids=template_ids,
            )
            for block_cfg in city_cfg.blocks:
                block = self._make_block(block_cfg, city_lookup)
                hostids.extend(block.generate(ctx))
        return hostids

    @staticmethod
    def _make_block(cfg: BlockConfig, city_lookup: dict[str, str]) -> TopologyBlock:
        if isinstance(cfg, RouterBlockConfig):
            peer_names = [city_lookup[c] for c in cfg.peer_cities]
            return RouterNode(peer_names=peer_names, index=cfg.index)
        if isinstance(cfg, HypervisorBlockConfig):
            return HypervisorCluster(
                mode=cfg.mode,
                vms_per_subnet=cfg.vms_per_subnet,
                subnet_count=cfg.subnet_count,
            )
        return ServerGroup(count=cfg.count)
