"""MapRenderer Protocol."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from zabbix_automap.contracts import (
    CleanupReport,
    RenderPlan,
    RenderedMap,
    RendererCapabilities,
)


@runtime_checkable
class MapRenderer(Protocol):
    """Translates a RenderPlan into target-system API calls. Idempotent."""

    name: str

    def render(self, plan: RenderPlan) -> RenderedMap:
        """Apply plan. Same plan → same result. Identified by automap_marker."""
        ...

    def cleanup(self, marker: str) -> CleanupReport:
        """Remove ONLY maps with marker. Never touches others (audit safety #12)."""
        ...

    def capabilities(self) -> RendererCapabilities:
        """What this renderer supports — for upstream validation."""
        ...
