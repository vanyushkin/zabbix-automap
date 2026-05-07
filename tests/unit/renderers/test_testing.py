from __future__ import annotations

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LayoutResult,
    MapDescriptor,
    NodeType,
    RenderPlan,
    TopologyTree,
)
from zabbix_automap.renderers._testing import CapturingMapRenderer
from zabbix_automap.renderers.base import MapRenderer


def _make_plan(name: str) -> RenderPlan:
    tree = TopologyTree(
        root=HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER)
    )
    layout = LayoutResult(
        tree=tree,
        canvas=Geometry(x=0, y=0, width=100, height=100),
        icon_size=48,
        scale=1.0,
    )
    return RenderPlan(
        descriptor=MapDescriptor(
            name=name,
            dimensions=Geometry(x=0, y=0, width=100, height=100),
            automap_marker="[automap-managed]",
        ),
        layout=layout,
    )


def test_implements_protocol() -> None:
    assert isinstance(CapturingMapRenderer(), MapRenderer)


def test_captures_plans_in_order() -> None:
    r = CapturingMapRenderer()
    p1 = _make_plan("automap-a")
    p2 = _make_plan("automap-b")

    r.render(p1)
    r.render(p2)

    assert len(r.captured_plans) == 2
    assert r.captured_plans[0].descriptor.name == "automap-a"
    assert r.captured_plans[1].descriptor.name == "automap-b"


def test_render_returns_unique_target_ids() -> None:
    r = CapturingMapRenderer()
    rm1 = r.render(_make_plan("automap-a"))
    rm2 = r.render(_make_plan("automap-b"))
    assert rm1.target_id != rm2.target_id


def test_cleanup_records_marker() -> None:
    r = CapturingMapRenderer()
    report = r.cleanup("[automap-managed]")
    assert report.removed_maps == []
    assert r.cleanup_calls == ["[automap-managed]"]


def test_capabilities_returns_full_support() -> None:
    r = CapturingMapRenderer()
    caps = r.capabilities()
    assert caps.supports_nested_maps is True
    assert caps.max_elements_per_map is None
