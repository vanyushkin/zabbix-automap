"""Topology tree types. Output of TopologyEngine."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from zabbix_automap.contracts.enriched import EnrichedHost
    from zabbix_automap.contracts.lanes import LaneGrid
    from zabbix_automap.contracts.layout import Geometry


# Type-safe geometry hint for layout anchoring hints
GeometryHint = Literal["bottom", "left-edge", "right-edge", "right"]


class NodeType(StrEnum):
    """Discrete kinds of HierarchyNode used by topology rules and the renderer."""

    CONTAINER = "container"
    HOST = "host"
    GATEWAY = "gateway"
    INTERNET = "internet"
    LOCALNET = "localnet"
    REFERENCE = "reference"
    WAYPOINT = "waypoint"


class LabelPlacement(StrEnum):
    """Where a link's metric label is displayed.

    Topology decision (router→cloud semantically wants link-line label,
    VM→cloud wants node label) — NOT a rendering hint.
    """

    NODE = "node"
    LINK_LINE = "link_line"
    NONE = "none"


@dataclass
class NodeMetadata:
    """Typed metadata. Replaces dict[str, object] from old models.HierarchyNode.

    ``kind`` is a rule-defined classifier (e.g. ``"subnet_subblock"``,
    ``"router_localnet"``) used by downstream rules to disambiguate
    structurally-similar nodes without parsing labels. ``extra`` is a
    string-only typed bag for rule-defined metadata (e.g. ``{"subnet":
    "10.0.0.0/24"}``). ``host_metrics`` carries ``ItemRef`` pairs that
    ``host_metric_stamping`` lifts off NODE-placement links and that the
    render policy materialises into icon-label macros.
    """

    host: EnrichedHost | None = None
    source_node_id: str | None = None
    applied_rules: list[str] = field(default_factory=list)
    kind: str | None = None
    extra: dict[str, str] = field(default_factory=dict)
    geometry_hint: GeometryHint | None = None
    host_metrics: dict[str, ItemRef] = field(default_factory=dict)
    lane_grid: LaneGrid | None = None


@dataclass
class HierarchyNode:
    """One node in the topology tree; container, host, or other ``NodeType``."""

    id: str
    label: str
    node_type: NodeType
    children: list[HierarchyNode] = field(default_factory=list)
    metadata: NodeMetadata = field(default_factory=NodeMetadata)
    geometry: Geometry | None = None


@dataclass(frozen=True)
class ItemRef:
    """Reference to a metric item, resolved by Source for use in macros."""

    item_id: str
    technical_host: str
    key: str


@dataclass
class TopologyLink:
    """Edge between two nodes plus optional metric items and label placement."""

    source_id: str
    target_id: str
    lca_node_id: str
    in_metric: ItemRef | None
    out_metric: ItemRef | None
    label_placement: LabelPlacement = LabelPlacement.NONE
    label_override: str = ""
    applied_rules: list[str] = field(default_factory=list)


@dataclass
class TopologyTree:
    """Output of TopologyEngine: rooted hierarchy plus the cross-tree link list."""

    root: HierarchyNode
    links: list[TopologyLink] = field(default_factory=list)
