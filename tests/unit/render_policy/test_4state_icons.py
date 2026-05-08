"""ElementVisual 4-state passthrough — RenderPolicy honours rule overrides."""

from __future__ import annotations

from zabbix_automap.config.render_policy import (
    ElementRule,
    ElementVisualSpec,
    RenderPolicyConfig,
)
from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LayoutResult,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.render_policy.policy import RenderPolicy


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=False,
        supports_explicit_layout=True,
    )


def test_render_policy_passes_4state_icons() -> None:
    cfg = RenderPolicyConfig(
        element_rules=[
            ElementRule(
                name="r",
                match_node_metadata_kind="internet_cloud",
                visual=ElementVisualSpec(
                    icon_id="Cloud",
                    icon_disabled="Cloud_red",
                    icon_maintenance="Cloud_grey",
                ),
            ),
        ],
    )
    cloud = HierarchyNode(
        id="c",
        label="Internet",
        node_type=NodeType.INTERNET,
        metadata=NodeMetadata(kind="internet_cloud"),
        geometry=Geometry(x=0, y=0, width=48, height=48),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[cloud],
        geometry=Geometry(x=0, y=0, width=200, height=200),
    )
    layout = LayoutResult(
        tree=TopologyTree(root=root, links=[]),
        canvas=Geometry(x=0, y=0, width=200, height=200),
        icon_size=48,
        scale=1.0,
    )

    plan = RenderPolicy(cfg, capabilities=_caps()).build_plan(layout, map_name="m")
    visual = plan.element_visuals["c"]
    assert visual.icon_id == "Cloud"
    assert visual.icon_disabled == "Cloud_red"
    assert visual.icon_maintenance == "Cloud_grey"
    assert visual.icon_off is None  # not overridden
