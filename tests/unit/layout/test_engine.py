# tests/unit/layout/test_engine.py
from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from tests.conftest import make_host
from zabbix_automap.builder.graph import build_tree
from zabbix_automap.config.schema import (
    ConnectivityConfig,
    GroupingConfig,
    GroupingLevel,
    LayoutConfig,
)
from zabbix_automap.layout.engine import compute_layout
from zabbix_automap.models import HierarchyNode, HierarchyTree


def _cfg() -> LayoutConfig:
    return LayoutConfig(
        padding=20, host_size=48, min_container_width=100, min_container_height=80, max_columns=4
    )


def _grouping() -> GroupingConfig:
    return GroupingConfig(
        strategy="inventory",
        levels=[GroupingLevel(inventory_field="location")],
        fallback_label="Unknown",
    )


def _conn() -> ConnectivityConfig:
    return ConnectivityConfig(internet_node=False)


def test_host_node_gets_host_size() -> None:
    node = HierarchyNode(id="h:1", label="srv", node_type="host")
    tree = HierarchyTree(
        root=HierarchyNode(id="root", label="N", node_type="container", children=[node])
    )
    compute_layout(tree, _cfg())
    assert node.width == 48
    assert node.height == 48


def test_container_wider_than_min() -> None:
    hosts = [make_host("1", "web-01", inventory={"location": "Russia"})]
    tree = build_tree(hosts, _grouping(), _conn())
    cfg = _cfg()
    compute_layout(tree, cfg)
    russia = next(n for n in tree.root.children if n.label == "Russia")
    assert russia.width >= cfg.min_container_width
    assert russia.height >= cfg.min_container_height


def test_gateway_placed_at_bottom() -> None:
    hosts = [
        make_host("1", "web-01", inventory={"location": "Russia"}),
        make_host("2", "router", inventory={"location": "Russia"}, is_gateway=True),
    ]
    tree = build_tree(hosts, _grouping(), _conn())
    cfg = _cfg()
    compute_layout(tree, cfg)
    russia = next(n for n in tree.root.children if n.label == "Russia")
    gw = next(n for n in russia.children if n.node_type == "gateway")
    web = next(n for n in russia.children if n.node_type == "host")
    assert gw.y > web.y  # gateway is lower


def _all_nodes(root: HierarchyNode) -> list[HierarchyNode]:
    result = [root]
    for child in root.children:
        result.extend(_all_nodes(child))
    return result


def _check_child_within_parent(parent: HierarchyNode) -> None:
    for child in parent.children:
        assert child.x >= parent.x, f"{child.label} left of parent {parent.label}"
        assert child.y >= parent.y, f"{child.label} above parent {parent.label}"
        assert child.x + child.width <= parent.x + parent.width, (
            f"{child.label} right edge outside {parent.label}"
        )
        assert child.y + child.height <= parent.y + parent.height, (
            f"{child.label} bottom edge outside {parent.label}"
        )
        _check_child_within_parent(child)


def _check_siblings_no_overlap(node: HierarchyNode) -> None:
    for i, a in enumerate(node.children):
        for b in node.children[i + 1 :]:
            overlap_x = a.x < b.x + b.width and b.x < a.x + a.width
            overlap_y = a.y < b.y + b.height and b.y < a.y + a.height
            assert not (overlap_x and overlap_y), f"{a.label} overlaps {b.label} in {node.label}"
    for child in node.children:
        _check_siblings_no_overlap(child)


@given(
    locations=st.lists(
        st.text(min_size=1, max_size=10, alphabet=st.characters(whitelist_categories=("Lu", "Ll"))),
        min_size=1,
        max_size=5,
    ),
    count=st.integers(min_value=1, max_value=20),
)
@settings(max_examples=50)
def test_property_children_within_parent(locations: list[str], count: int) -> None:
    hosts = [
        make_host(str(i), f"h{i}", inventory={"location": locations[i % len(locations)]})
        for i in range(count)
    ]
    tree = build_tree(hosts, _grouping(), _conn())
    compute_layout(tree, _cfg())
    _check_child_within_parent(tree.root)


@given(
    locations=st.lists(
        st.text(min_size=1, max_size=10, alphabet=st.characters(whitelist_categories=("Lu", "Ll"))),
        min_size=1,
        max_size=5,
    ),
    count=st.integers(min_value=2, max_value=20),
)
@settings(max_examples=50)
def test_property_no_sibling_overlap(locations: list[str], count: int) -> None:
    hosts = [
        make_host(str(i), f"h{i}", inventory={"location": locations[i % len(locations)]})
        for i in range(count)
    ]
    tree = build_tree(hosts, _grouping(), _conn())
    compute_layout(tree, _cfg())
    _check_siblings_no_overlap(tree.root)
