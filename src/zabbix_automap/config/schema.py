from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

HypervisorMode = Literal["small", "large", "shared"]


class ZabbixConfig(BaseModel):
    url: str
    api_token: str | None = None
    user: str | None = None
    password: str | None = None

    @model_validator(mode="after")
    def check_auth(self) -> ZabbixConfig:
        has_token = bool(self.api_token)
        has_userpass = bool(self.user and self.password)
        if not has_token and not has_userpass:
            raise ValueError("Provide api_token or both user and password")
        return self


class GroupingLevel(BaseModel):
    inventory_field: str
    fallback_to_parent: bool = False


class GroupingConfig(BaseModel):
    strategy: Literal["inventory", "hostgroup"]
    levels: list[GroupingLevel] = Field(default_factory=list)
    fallback_label: str = "Unknown"


class ConnectivityConfig(BaseModel):
    internet_node: bool = True
    gateway_group: str = "Routers"
    peer_macro: str = "{$AUTOMAP_PEER}"
    peer_inventory_field: str = "notes"
    link_in_item: str = "net.if.in[{$LINK_IF}]"
    link_out_item: str = "net.if.out[{$LINK_IF}]"
    localnet_node: bool = True
    lan_in_item: str = "net.if.in[{$LINK_LAN_IF}]"
    lan_out_item: str = "net.if.out[{$LINK_LAN_IF}]"
    hypervisor_group: str = "Hypervisors"


class MapConfig(BaseModel):
    root_name: str = "Network Overview"
    name_prefix: str = "automap"
    width: int = Field(default=1920, gt=0)
    height: int = Field(default=1080, gt=0)
    auto_size: bool = False
    update_existing: bool = True
    generate_global: bool = True
    global_map_name: str = "Network Global"


class LayoutConfig(BaseModel):
    padding: int = Field(default=40, ge=0)
    host_size: int = Field(default=48, gt=0)
    min_container_width: int = Field(default=200, ge=0)
    min_container_height: int = Field(default=150, ge=0)
    max_columns: int = Field(default=6, gt=0)
    root_max_columns: int | None = Field(default=None, gt=0)


# ── Generator topology block models ──────────────────────────────────────────


class RouterBlockConfig(BaseModel):
    type: Literal["router"] = "router"
    index: int = 0
    peer_cities: list[str] = Field(default_factory=list)
    os_type: Literal["linux", "snmp"] = "linux"
    host_networks: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _normalise_peer_city(cls, data: object) -> object:
        if isinstance(data, dict) and "peer_city" in data:
            city = data.get("peer_city")
            result = {k: v for k, v in data.items() if k != "peer_city"}
            if "peer_cities" in result:
                raise ValueError(
                    "Provide either 'peer_city' (singular alias) or 'peer_cities', not both"
                )
            result["peer_cities"] = [city] if city is not None else []
            return result
        return data


class HypervisorBlockConfig(BaseModel):
    type: Literal["hypervisor_cluster"] = "hypervisor_cluster"
    mode: HypervisorMode = "small"
    vms_per_subnet: int = 5
    subnet_count: int = 7


class ServerGroupConfig(BaseModel):
    type: Literal["server_group"] = "server_group"
    count: int = 3


BlockConfig = Annotated[
    RouterBlockConfig | HypervisorBlockConfig | ServerGroupConfig,
    Field(discriminator="type"),
]


class CityConfig(BaseModel):
    location: str
    city: str
    blocks: list[BlockConfig]


# ── Generator config ──────────────────────────────────────────────────────────


class GeneratorConfig(BaseModel):
    tag_prefix: str = "automap-generated"
    seed: int | None = None
    metrics_seed: int | None = None  # if None, falls back to cfg.generator.seed
    metrics_interval: int = 60
    topology: list[CityConfig] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_topology(self) -> GeneratorConfig:
        if not self.topology:
            return self
        city_names = {c.city for c in self.topology}
        cities_with_primary_router = {
            c.city
            for c in self.topology
            for b in c.blocks
            if isinstance(b, RouterBlockConfig) and b.index == 0
        }
        for city_cfg in self.topology:
            for block in city_cfg.blocks:
                if not isinstance(block, RouterBlockConfig):
                    continue
                for peer_city in block.peer_cities:
                    if peer_city not in city_names:
                        raise ValueError(
                            f"peer_cities references unknown city {peer_city!r}; "
                            f"known cities: {sorted(city_names)}"
                        )
                    if peer_city not in cities_with_primary_router:
                        raise ValueError(
                            f"peer_cities references city {peer_city!r} which has "
                            f"no router block with index=0"
                        )
        return self


class AppConfig(BaseModel):
    zabbix: ZabbixConfig
    map: MapConfig = Field(default_factory=MapConfig)
    grouping: GroupingConfig
    connectivity: ConnectivityConfig = Field(default_factory=ConnectivityConfig)
    layout: LayoutConfig = Field(default_factory=LayoutConfig)
    generator: GeneratorConfig = Field(default_factory=GeneratorConfig)
    dry_run: bool = False
    log_level: str = "INFO"
