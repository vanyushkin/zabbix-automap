from __future__ import annotations

from zabbix_automap.config.render_policy import RenderPolicyConfig
from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    ItemRef,
    LayoutResult,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.render_policy.policy import RenderPolicy

_CAPS = RendererCapabilities(
    supports_nested_maps=False,
    supports_link_labels=True,
    supports_macros_in_labels=True,
    max_elements_per_map=None,
    supports_dynamic_metrics=False,
    supports_explicit_layout=True,
)


def _layout_with_waypoint(*, label_text: str, with_metrics: bool) -> LayoutResult:
    md_extra = {"hosts_label": "true", "label_text": label_text}
    md_metrics: dict[str, ItemRef] = {}
    if with_metrics:
        md_metrics["in"] = ItemRef(item_id="i1", technical_host="h", key="net.if.in[eth0]")
        md_metrics["out"] = ItemRef(item_id="i2", technical_host="h", key="net.if.out[eth0]")
    wp = HierarchyNode(
        id="wp:1",
        label="",
        node_type=NodeType.WAYPOINT,
        geometry=Geometry(x=10, y=10, width=24, height=24),
        metadata=NodeMetadata(
            kind="waypoint",
            applied_rules=["edge_router"],
            extra=md_extra,
            host_metrics=md_metrics,
        ),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[wp],
        geometry=Geometry(x=0, y=0, width=200, height=200),
    )
    return LayoutResult(
        tree=TopologyTree(root=root),
        canvas=Geometry(x=0, y=0, width=200, height=200),
        icon_size=24,
        scale=1.0,
    )


def test_waypoint_visual_uses_automap_waypoint_icon() -> None:
    policy = RenderPolicy(RenderPolicyConfig(), _CAPS)
    plan = policy.build_plan(_layout_with_waypoint(label_text="10.0.0.1", with_metrics=False), "m")
    assert plan.element_visuals["wp:1"].icon_id == "Automap_Waypoint"


def test_waypoint_label_text_set_from_metadata_extra() -> None:
    policy = RenderPolicy(RenderPolicyConfig(), _CAPS)
    plan = policy.build_plan(_layout_with_waypoint(label_text="10.0.0.1", with_metrics=False), "m")
    assert plan.element_visuals["wp:1"].label_text == "10.0.0.1"


def test_waypoint_metric_template_only_with_refs() -> None:
    policy = RenderPolicy(RenderPolicyConfig(), _CAPS)
    plan_no = policy.build_plan(_layout_with_waypoint(label_text="x", with_metrics=False), "m")
    assert plan_no.element_visuals["wp:1"].metric_template == ""
    plan_yes = policy.build_plan(_layout_with_waypoint(label_text="x", with_metrics=True), "m")
    assert plan_yes.element_visuals["wp:1"].metric_template == "↑${in}\n↓${out}"
