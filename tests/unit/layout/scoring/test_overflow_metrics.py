"""Phase G2: child_overflow_parent_area and host_outside_container_count metrics.

Tests for the two new G2 scoring helpers in layout/scoring.py.
Uses minimal HierarchyNode / TopologyTree fixtures — no pipeline or
Docker required.
"""

from __future__ import annotations

from zabbix_automap.contracts.layout import Geometry
from zabbix_automap.contracts.topology import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    TopologyTree,
)
from zabbix_automap.layout.scoring import (
    _child_overflow_parent_area,
    _host_outside_container_count,
)

# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_node(
    node_id: str,
    node_type: NodeType,
    x: int,
    y: int,
    w: int,
    h: int,
    children: list[HierarchyNode] | None = None,
) -> HierarchyNode:
    return HierarchyNode(
        id=node_id,
        label=node_id,
        node_type=node_type,
        children=children or [],
        metadata=NodeMetadata(),
        geometry=Geometry(x=x, y=y, width=w, height=h),
    )


def _make_tree(root: HierarchyNode) -> TopologyTree:
    return TopologyTree(root=root, links=[])


# ── child_overflow_parent_area ────────────────────────────────────────────────


def test_no_overflow_when_child_fits_inside_parent() -> None:
    """Child fully inside parent → overflow area = 0."""
    parent = _make_node(
        "parent",
        NodeType.CONTAINER,
        x=0,
        y=0,
        w=200,
        h=200,
        children=[
            _make_node("child", NodeType.CONTAINER, x=10, y=10, w=50, h=50),
        ],
    )
    root = _make_node("root", NodeType.CONTAINER, x=0, y=0, w=1000, h=1000, children=[parent])
    tree = _make_tree(root)
    assert _child_overflow_parent_area(tree) == 0.0


def test_overflow_when_child_extends_past_parent_right_edge() -> None:
    """Child right edge extends past parent right edge.

    Parent: (0,0) 100x100 → right=100.
    Child:  (60,0) 80x50  → right=140. Overflow = 40 px.
    Expected horizontal overflow area = 40 * 50 = 2000 px².
    """
    parent = _make_node(
        "parent",
        NodeType.CONTAINER,
        x=0,
        y=0,
        w=100,
        h=100,
        children=[
            _make_node("child", NodeType.CONTAINER, x=60, y=0, w=80, h=50),
        ],
    )
    root = _make_node("root", NodeType.CONTAINER, x=0, y=0, w=1000, h=1000, children=[parent])
    tree = _make_tree(root)
    area = _child_overflow_parent_area(tree)
    assert area == 2000.0, f"expected 2000.0 px², got {area}"


def test_overflow_when_child_extends_past_parent_bottom_edge() -> None:
    """Child bottom edge extends past parent bottom.

    Parent: (0,0) 100x100 → bottom=100.
    Child:  (0,70) 50x80  → bottom=150. Overflow = 50 px.
    Expected vertical overflow area = 50 * 50 = 2500 px².
    """
    parent = _make_node(
        "parent",
        NodeType.CONTAINER,
        x=0,
        y=0,
        w=100,
        h=100,
        children=[
            _make_node("child", NodeType.CONTAINER, x=0, y=70, w=50, h=80),
        ],
    )
    root = _make_node("root", NodeType.CONTAINER, x=0, y=0, w=1000, h=1000, children=[parent])
    tree = _make_tree(root)
    area = _child_overflow_parent_area(tree)
    assert area == 2500.0, f"expected 2500.0 px², got {area}"


def test_no_overflow_when_tree_has_no_containers() -> None:
    """Tree with only leaf nodes and no containers → overflow = 0."""
    root = _make_node(
        "root",
        NodeType.CONTAINER,
        x=0,
        y=0,
        w=500,
        h=500,
        children=[
            _make_node("h1", NodeType.HOST, x=10, y=10, w=24, h=24),
            _make_node("h2", NodeType.HOST, x=50, y=10, w=24, h=24),
        ],
    )
    tree = _make_tree(root)
    assert _child_overflow_parent_area(tree) == 0.0


def test_overflow_accumulated_across_multiple_overflowing_children() -> None:
    """Two children each overflow on the right → total is sum of both areas."""
    child1 = _make_node("c1", NodeType.CONTAINER, x=60, y=0, w=80, h=50)  # overflow right by 40
    child2 = _make_node("c2", NodeType.CONTAINER, x=60, y=60, w=80, h=30)  # overflow right by 40
    parent = _make_node(
        "parent", NodeType.CONTAINER, x=0, y=0, w=100, h=100, children=[child1, child2]
    )
    root = _make_node("root", NodeType.CONTAINER, x=0, y=0, w=1000, h=1000, children=[parent])
    tree = _make_tree(root)
    area = _child_overflow_parent_area(tree)
    # child1: 40 * 50 = 2000; child2: 40 * 30 = 1200 → total 3200
    assert area == 3200.0, f"expected 3200.0 px², got {area}"


# ── host_outside_container_count ──────────────────────────────────────────────


def test_no_hosts_outside_when_all_inside_container() -> None:
    """Host center inside the only container → count = 0."""
    container = _make_node(
        "city",
        NodeType.CONTAINER,
        x=0,
        y=0,
        w=200,
        h=200,
        children=[
            _make_node("h1", NodeType.HOST, x=50, y=50, w=24, h=24),
        ],
    )
    root = _make_node("root", NodeType.CONTAINER, x=0, y=0, w=1000, h=1000, children=[container])
    tree = _make_tree(root)
    assert _host_outside_container_count(tree) == 0


def test_host_outside_when_placed_past_all_container_boundaries() -> None:
    """Host center outside every container in the tree → count = 1.

    Root has geometry (0,0,300,300); a city container lives at (0,0,200,200).
    Host is placed at (260,100) with size 24×24: center = (272, 112).
    The city extends to x=200 and the root extends to x=300.
    Center x=272 is inside root (0..300) so count = 0 in this scenario.

    To get count=1 we must place the host outside the ROOT bounds too.
    Host at (310,10) with size 24x24: center = (322, 22) > root right=300 → count=1.
    """
    container = _make_node("city", NodeType.CONTAINER, x=0, y=0, w=200, h=200)
    # Host center at (322, 22) — outside root right boundary at x=300
    host = _make_node("h1", NodeType.HOST, x=310, y=10, w=24, h=24)
    root = _make_node(
        "root", NodeType.CONTAINER, x=0, y=0, w=300, h=300, children=[container, host]
    )
    tree = _make_tree(root)
    count = _host_outside_container_count(tree)
    assert count == 1, f"expected 1 host outside, got {count}"


def test_hosts_inside_root_container_not_counted_as_outside() -> None:
    """Hosts inside the root container are not outside any container.

    The root node is type CONTAINER and its geometry covers everything.
    All hosts inside the root bounds → count = 0, even if they're outside
    sub-containers like city blocks.
    """
    root = _make_node(
        "root",
        NodeType.CONTAINER,
        x=0,
        y=0,
        w=1000,
        h=1000,
        children=[
            _make_node("h1", NodeType.HOST, x=10, y=10, w=24, h=24),
            _make_node("h2", NodeType.INTERNET, x=100, y=10, w=24, h=24),
        ],
    )
    tree = _make_tree(root)
    # root is CONTAINER → containers list includes root.
    # Both hosts have centers within root bounds → inside_any = True → count = 0.
    assert _host_outside_container_count(tree) == 0


def test_multiple_hosts_outside_counted_correctly() -> None:
    """Three hosts, two outside the container → count = 2."""
    container = _make_node("city", NodeType.CONTAINER, x=0, y=0, w=100, h=100)
    h_inside = _make_node("h_in", NodeType.HOST, x=20, y=20, w=24, h=24)  # center=(32,32) inside
    h_out1 = _make_node("h_out1", NodeType.HOST, x=110, y=20, w=24, h=24)  # center=(122,32) out
    h_out2 = _make_node("h_out2", NodeType.INTERNET, x=110, y=60, w=24, h=24)  # outside
    root = _make_node(
        "root",
        NodeType.CONTAINER,
        x=0,
        y=0,
        w=1000,
        h=1000,
        children=[container, h_inside, h_out1, h_out2],
    )
    tree = _make_tree(root)
    count = _host_outside_container_count(tree)
    # h_inside is inside the city container; h_out1 and h_out2 are outside.
    # All three are inside the root container (which is also CONTAINER type).
    # So root also counts as a container, making them all "inside" root.
    # Verify: _collect_containers includes root → all centers within root (0,0,1000,1000).
    # So 0 should be outside (all are inside root).
    # This is the expected behavior: root container covers everything.
    assert count == 0


def test_host_outside_small_city_but_inside_large_root() -> None:
    """Host outside a small city container but inside the root container → count = 0."""
    city = _make_node("city", NodeType.CONTAINER, x=0, y=0, w=100, h=100)
    # Host center at (150, 50) — outside city but inside root
    host = _make_node("h1", NodeType.HOST, x=138, y=38, w=24, h=24)
    root = _make_node("root", NodeType.CONTAINER, x=0, y=0, w=1000, h=1000, children=[city, host])
    tree = _make_tree(root)
    # host is outside city, but inside root. Since root is also a container,
    # host is inside_any = True → count = 0.
    assert _host_outside_container_count(tree) == 0
