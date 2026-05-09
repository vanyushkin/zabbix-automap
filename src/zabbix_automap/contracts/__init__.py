"""Typed contracts between pipeline layers.

This is the FIRST stop for any new developer. Every typed dataclass and
pydantic model that flows between layers lives here.
"""

from zabbix_automap.contracts.enriched import EnrichedHost, ResolvedField
from zabbix_automap.contracts.facts import HostInterface, HostItem, RawHostFacts
from zabbix_automap.contracts.lanes import LaneGrid, LaneSegment
from zabbix_automap.contracts.layout import Geometry, LayoutResult
from zabbix_automap.contracts.pareto import (
    ObjectiveVector,
    dominates,
    pareto_front,
)
from zabbix_automap.contracts.primitives import (
    ClientClaim,
    HypervisorClusterPrimitive,
    RouterPrimitive,
    ServerGroupPrimitive,
    TopologyPrimitive,
    TopologyPrimitiveUnion,
)
from zabbix_automap.contracts.render import (
    CleanupReport,
    ElementVisual,
    LinkVisual,
    MapDescriptor,
    RenderedMap,
    RendererCapabilities,
    RenderPlan,
)
from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    LabelBox,
    Metrics,
    ScoreWeights,
    ScoringGeometry,
)
from zabbix_automap.contracts.search import (
    IterationCandidate,
    SearchBudget,
    SearchResult,
    StoppedReason,
)
from zabbix_automap.contracts.topology import (
    GeometryHint,
    HierarchyNode,
    ItemRef,
    LabelPlacement,
    NodeMetadata,
    NodeType,
    TopologyLink,
    TopologyTree,
)

__all__ = [
    # facts
    "RawHostFacts",
    "HostInterface",
    "HostItem",
    # enriched
    "ResolvedField",
    "EnrichedHost",
    # topology
    "TopologyTree",
    "HierarchyNode",
    "NodeType",
    "NodeMetadata",
    "TopologyLink",
    "ItemRef",
    "LabelPlacement",
    "GeometryHint",
    # lanes
    "LaneGrid",
    "LaneSegment",
    # layout
    "LayoutResult",
    "Geometry",
    # render
    "RenderPlan",
    "ElementVisual",
    "LinkVisual",
    "MapDescriptor",
    "RenderedMap",
    "RendererCapabilities",
    "CleanupReport",
    # primitives
    "TopologyPrimitive",
    "TopologyPrimitiveUnion",
    "RouterPrimitive",
    "HypervisorClusterPrimitive",
    "ServerGroupPrimitive",
    "ClientClaim",
    # scoring
    "CanvasTarget",
    "LabelBox",
    "ScoringGeometry",
    "ScoreWeights",
    "Metrics",
    # pareto
    "ObjectiveVector",
    "dominates",
    "pareto_front",
    # search
    "SearchBudget",
    "IterationCandidate",
    "SearchResult",
    "StoppedReason",
]
