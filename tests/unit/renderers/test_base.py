from __future__ import annotations

from zabbix_automap.contracts import (
    CleanupReport,
    Geometry,
    HierarchyNode,
    LayoutResult,
    MapDescriptor,
    NodeType,
    RenderPlan,
    RenderedMap,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.renderers.base import MapRenderer


def test_protocol_accepts_duck_typed_impl() -> None:
    class StubRenderer:
        name: str = "stub"

        def render(self, plan: RenderPlan) -> RenderedMap:
            return RenderedMap(target_id="stub", name=plan.descriptor.name, url=None)

        def cleanup(self, marker: str) -> CleanupReport:
            return CleanupReport(removed_maps=[], skipped_maps=[], errors=[])

        def capabilities(self) -> RendererCapabilities:
            return RendererCapabilities(
                supports_nested_maps=True,
                supports_link_labels=True,
                supports_macros_in_labels=True,
                max_elements_per_map=None,
                supports_dynamic_metrics=True,
                supports_explicit_layout=True,
            )

    assert isinstance(StubRenderer(), MapRenderer)
