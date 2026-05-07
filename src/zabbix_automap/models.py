from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

NodeType = Literal["container", "host", "gateway", "internet", "localnet"]


@dataclass
class RawHost:  # pylint: disable=too-many-instance-attributes
    host_id: str
    hostname: str
    display_name: str
    inventory: dict[str, str]
    groups: list[str]
    macros: dict[str, str]  # e.g. {"{$AUTOMAP_PEER}": "router-fra"}
    is_gateway: bool
    ip: str  # primary interface IP, empty string when unavailable
    link_in_item_id: str  # empty string if not found
    link_out_item_id: str  # empty string if not found
    # new fields — all have defaults for backward compat
    host_type: str = ""
    host_networks: list[str] = field(default_factory=list)
    is_hypervisor: bool = False
    lan_in_item_id: str = ""
    lan_out_item_id: str = ""


@dataclass
class HierarchyNode:
    id: str
    label: str
    node_type: NodeType
    children: list[HierarchyNode] = field(default_factory=list)
    metadata: dict[str, object] = field(default_factory=dict)
    # populated by layout engine
    x: int = 0
    y: int = 0
    width: int = 0
    height: int = 0


@dataclass
class TopologyLink:
    source_id: str  # HierarchyNode.id of source gateway
    target_id: str  # HierarchyNode.id of target gateway or "internet"
    in_item_id: str  # Zabbix item id for inbound bps
    out_item_id: str  # Zabbix item id for outbound bps
    lca_node_id: str  # id of lowest common ancestor container
    # True → renderer shows speed on the link line (router→cloud links only)
    label_on_link: bool = False


@dataclass
class HierarchyTree:
    root: HierarchyNode
    links: list[TopologyLink] = field(default_factory=list)
