"""Test-only renderer that captures RenderPlans for assertion. NO Docker."""

from __future__ import annotations

from dataclasses import dataclass, field

from zabbix_automap.contracts import (
    CleanupReport,
    RenderedMap,
    RendererCapabilities,
    RenderPlan,
)


@dataclass
class CapturingMapRenderer:
    """Captures RenderPlans for snapshot/structural assertion in unit tests.

    Asserts on the PLAN we *intend* to render. Does not verify Zabbix accepts
    the plan — that's what tests/integration/test_zabbix_renderer.py is for.
    """

    name: str = "capturing"
    captured_plans: list[RenderPlan] = field(default_factory=list)
    cleanup_calls: list[str] = field(default_factory=list)

    def render(self, plan: RenderPlan) -> RenderedMap:
        """Append ``plan`` to ``captured_plans`` and return a synthetic ``RenderedMap``."""
        self.captured_plans.append(plan)
        return RenderedMap(
            target_id=f"capture-{len(self.captured_plans)}",
            name=plan.descriptor.name,
            url=None,
        )

    def cleanup(self, marker: str) -> CleanupReport:
        """Record the marker on ``cleanup_calls`` and return an empty report."""
        self.cleanup_calls.append(marker)
        return CleanupReport(removed_maps=[], skipped_maps=[], errors=[])

    def capabilities(self) -> RendererCapabilities:
        """Permissive capabilities — every feature flag enabled, no element cap."""
        return RendererCapabilities(
            supports_nested_maps=True,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=None,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
        )
