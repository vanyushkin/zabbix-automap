from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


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


class MapConfig(BaseModel):
    root_name: str = "Network Overview"
    name_prefix: str = "automap"
    width: int = 1920
    height: int = 1080
    update_existing: bool = True
    generate_global: bool = True
    global_map_name: str = "Network Global"


class LayoutConfig(BaseModel):
    padding: int = 40
    host_size: int = 48
    min_container_width: int = 200
    min_container_height: int = 150
    max_columns: int = 6


class GeneratorConfig(BaseModel):
    tag_prefix: str = "automap-generated"
    preset: Literal["datacenter", "network", "flat", "mixed"] = "datacenter"
    host_count: int = 50
    seed: int | None = None
    metrics_seed: int | None = None  # if None, falls back to cfg.generator.seed
    metrics_interval: int = 60


class AppConfig(BaseModel):
    zabbix: ZabbixConfig
    map: MapConfig = Field(default_factory=MapConfig)
    grouping: GroupingConfig
    connectivity: ConnectivityConfig = Field(default_factory=ConnectivityConfig)
    layout: LayoutConfig = Field(default_factory=LayoutConfig)
    generator: GeneratorConfig = Field(default_factory=GeneratorConfig)
    dry_run: bool = False
    log_level: str = "INFO"
