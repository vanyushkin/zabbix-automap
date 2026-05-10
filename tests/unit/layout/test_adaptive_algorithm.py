"""Tests for AdaptiveLayoutAlgorithm against the new typed contracts.

These tests exercise the LayoutAlgorithm Protocol implementation that consumes
TopologyTree (from contracts) and writes Geometry to HierarchyNode.geometry.
"""

from __future__ import annotations

import string
from collections.abc import Iterator
from unittest.mock import patch

from hypothesis import given, settings
from hypothesis import strategies as st

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LayoutResult,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm
from zabbix_automap.layout.base import LayoutAlgorithm


def _caps(*, max_elements: int | None = None) -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=True,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=max_elements,
        supports_dynamic_metrics=False,
        supports_explicit_layout=True,
    )


def _walk(node: HierarchyNode) -> Iterator[HierarchyNode]:
    yield node
    for child in node.children:
        yield from _walk(child)


def _container(node_id: str, label: str, children: list[HierarchyNode]) -> HierarchyNode:
    return HierarchyNode(id=node_id, label=label, node_type=NodeType.CONTAINER, children=children)


def _host(node_id: str, label: str) -> HierarchyNode:
    return HierarchyNode(id=node_id, label=label, node_type=NodeType.HOST)


def _gateway(node_id: str, label: str) -> HierarchyNode:
    return HierarchyNode(id=node_id, label=label, node_type=NodeType.GATEWAY)


def test_satisfies_layout_algorithm_protocol() -> None:
    assert isinstance(AdaptiveLayoutAlgorithm(), LayoutAlgorithm)


def test_name_attribute_is_adaptive() -> None:
    assert AdaptiveLayoutAlgorithm().name == "adaptive"


def _by_id(root: HierarchyNode, node_id: str) -> HierarchyNode:
    """Find a node by id in the result tree (compute() returns a fresh clone)."""
    for n in _walk(root):
        if n.id == node_id:
            return n
    raise AssertionError(f"node {node_id} not found in result tree")


def test_empty_tree_returns_layout_result_with_geometry_on_root() -> None:
    tree = TopologyTree(root=HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER))
    result = AdaptiveLayoutAlgorithm().compute(tree, _caps())
    assert isinstance(result, LayoutResult)
    assert result.tree.root.geometry is not None
    # Empty container still has positive (min) dimensions.
    assert result.tree.root.geometry.width > 0
    assert result.tree.root.geometry.height > 0


def test_single_host_gets_geometry() -> None:
    host = _host("h:1", "server-01")
    tree = TopologyTree(root=_container("root", "Root", [_container("c", "C", [host])]))
    result = AdaptiveLayoutAlgorithm().compute(tree, _caps())
    out_host = _by_id(result.tree.root, "h:1")
    assert out_host.geometry is not None
    assert result.icon_size > 0
    assert out_host.geometry.width == result.icon_size
    assert out_host.geometry.height == result.icon_size


def test_every_node_gets_geometry_assigned() -> None:
    hosts = [_host(f"h:{i}", f"server-{i:02d}") for i in range(5)]
    russia = _container("c:russia", "Russia", hosts)
    tree = TopologyTree(root=_container("root", "Root", [russia]))
    result = AdaptiveLayoutAlgorithm().compute(tree, _caps())
    for node in _walk(result.tree.root):
        assert node.geometry is not None, f"{node.id} missing geometry"


def test_canvas_dimensions_match_default_canvas_for_small_topology() -> None:
    """Without an explicit canvas the algorithm uses defaults; the LayoutResult
    canvas dimensions must be positive integers.
    """
    hosts = [_host(f"h:{i}", f"server-{i:02d}") for i in range(3)]
    russia = _container("c:russia", "Russia", hosts)
    tree = TopologyTree(root=_container("root", "Root", [russia]))
    result = AdaptiveLayoutAlgorithm().compute(tree, _caps())
    assert result.canvas.width > 0
    assert result.canvas.height > 0


def test_scale_above_one_for_tiny_topology_on_default_canvas() -> None:
    """3 hosts on a 1920x1080 canvas → scale > 1.0 (per CLAUDE.md design note)."""
    hosts = [_host(f"h:{i}", f"server-{i:02d}") for i in range(3)]
    russia = _container("c:russia", "Russia", hosts)
    tree = TopologyTree(root=_container("root", "Root", [russia]))
    result = AdaptiveLayoutAlgorithm(map_width=1920, map_height=1080).compute(tree, _caps())
    assert result.scale > 1.0


def test_scale_at_or_below_one_for_large_topology_on_small_canvas() -> None:
    """200 hosts on 400x300 canvas → scale ≤ 1.0 (will likely overflow)."""
    hosts = [_host(f"h:{i}", f"server-{i:02d}") for i in range(200)]
    russia = _container("c:russia", "Russia", hosts)
    tree = TopologyTree(root=_container("root", "Root", [russia]))
    result = AdaptiveLayoutAlgorithm(map_width=400, map_height=300).compute(tree, _caps())
    assert result.scale <= 1.0


def test_no_overlap_among_sibling_host_geometries() -> None:
    hosts = [_host(f"h:{i}", f"server-{i:02d}") for i in range(8)]
    russia = _container("c:russia", "Russia", hosts)
    tree = TopologyTree(root=_container("root", "Root", [russia]))
    result = AdaptiveLayoutAlgorithm().compute(tree, _caps())
    out_hosts = [_by_id(result.tree.root, h.id) for h in hosts]
    for i, a in enumerate(out_hosts):
        for b in out_hosts[i + 1 :]:
            assert a.geometry is not None
            assert b.geometry is not None
            overlap_x = (
                a.geometry.x < b.geometry.x + b.geometry.width
                and b.geometry.x < a.geometry.x + a.geometry.width
            )
            overlap_y = (
                a.geometry.y < b.geometry.y + b.geometry.height
                and b.geometry.y < a.geometry.y + a.geometry.height
            )
            assert not (overlap_x and overlap_y), (
                f"{a.label} overlaps {b.label}: {a.geometry} vs {b.geometry}"
            )


def test_children_within_parent_bounds() -> None:
    hosts = [_host(f"h:{i}", f"server-{i:02d}") for i in range(6)]
    russia = _container("c:russia", "Russia", hosts)
    tree = TopologyTree(root=_container("root", "Root", [russia]))
    result = AdaptiveLayoutAlgorithm().compute(tree, _caps())
    out_russia = _by_id(result.tree.root, "c:russia")
    assert out_russia.geometry is not None
    for h in hosts:
        out_h = _by_id(result.tree.root, h.id)
        assert out_h.geometry is not None
        oh = out_h.geometry
        orr = out_russia.geometry
        assert oh.x >= orr.x
        assert oh.y >= orr.y
        assert oh.x + oh.width <= orr.x + orr.width
        assert oh.y + oh.height <= orr.y + orr.height


def test_fit_to_content_canvas_matches_root_dimensions() -> None:
    hosts = [_host(f"h:{i}", f"server-{i:02d}") for i in range(4)]
    russia = _container("c:russia", "Russia", hosts)
    tree = TopologyTree(root=_container("root", "Root", [russia]))
    result = AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content").compute(tree, _caps())
    assert result.scale == 1.0
    assert result.tree.root.geometry is not None
    assert result.canvas.width == result.tree.root.geometry.width
    assert result.canvas.height == result.tree.root.geometry.height


def test_gateway_placed_below_regular_siblings() -> None:
    web = _host("h:web", "web-01")
    gw = _gateway("h:gw", "router-01")
    russia = _container("c:russia", "Russia", [web, gw])
    tree = TopologyTree(root=_container("root", "Root", [russia]))
    result = AdaptiveLayoutAlgorithm().compute(tree, _caps())
    out_web = _by_id(result.tree.root, "h:web")
    out_gw = _by_id(result.tree.root, "h:gw")
    assert out_web.geometry is not None
    assert out_gw.geometry is not None
    assert out_gw.geometry.y > out_web.geometry.y


def test_reference_node_sized_as_leaf() -> None:
    """A REFERENCE node sizes to host_size, not to the min-container box.

    Pre-fix REFERENCE was treated as a non-leaf and inherited container
    sizing, creating overlap when references and hosts were siblings.
    """
    ref = HierarchyNode(id="ref:host:1@root", label="r1", node_type=NodeType.REFERENCE)
    host = HierarchyNode(id="host:1", label="h1", node_type=NodeType.HOST)
    root = HierarchyNode(id="root", label="r", node_type=NodeType.CONTAINER, children=[host, ref])
    tree = TopologyTree(root=root)
    result = AdaptiveLayoutAlgorithm(host_size=48).compute(tree, _caps())
    out_host = _by_id(result.tree.root, "host:1")
    out_ref = _by_id(result.tree.root, "ref:host:1@root")
    assert out_host.geometry is not None and out_ref.geometry is not None
    # Both leaves end up at the same height — reference is no longer puffed
    # up to min_container_height.
    assert out_host.geometry.height == out_ref.geometry.height


def test_short_row_does_not_inherit_tall_row_height() -> None:
    """A grid with a tall row (a sub-container) and short rows (bare leaves)
    must use each row's own max for vertical packing — not the global max."""
    h1 = HierarchyNode(id="h1", label="h1", node_type=NodeType.HOST)
    h2 = HierarchyNode(id="h2", label="h2", node_type=NodeType.HOST)
    deep_leaf = HierarchyNode(id="d1", label="d1", node_type=NodeType.HOST)
    deep = HierarchyNode(
        id="deep", label="Deep", node_type=NodeType.CONTAINER, children=[deep_leaf]
    )
    root = HierarchyNode(
        id="root",
        label="r",
        node_type=NodeType.CONTAINER,
        children=[h1, h2, deep],
    )
    tree = TopologyTree(root=root)
    layout = AdaptiveLayoutAlgorithm(
        host_size=48, padding=20, max_columns=2, canvas_strategy="fit_to_content"
    )
    result = layout.compute(tree, _caps())
    out_deep = _by_id(result.tree.root, "deep")
    out_root = result.tree.root
    assert out_deep.geometry is not None and out_root.geometry is not None
    # Worst-case (global-max) envelope: 2 rows, both inflated to deep.height.
    worst_case = 2 * out_deep.geometry.height + 3 * 20
    assert out_root.geometry.height < worst_case


def test_leaf_cell_width_called_once_per_icon_size_in_fixed_canvas() -> None:
    """In fixed-canvas mode the icon-size × root-cols search would re-call
    _leaf_cell_width many times per leaf without the cache. With the cache,
    each (host_size, node_id) pair computes at most once per root_cols probe
    at the chosen icon size.

    L1 (Phase L1) collects ALL fitting root_cols for the best icon_size rather
    than short-circuiting at the first fit. The cache still prevents redundant
    work across icon_sizes; the bound is now:
      8 leaves × max_root_cols (8) × 2 phases (size + place) = 128.
    Without the cache, the full search space would be
      8 leaves × 8 root_cols × 5 icon_sizes × 2 phases ≈ 640 calls.
    """
    leaves = [HierarchyNode(id=f"h{i}", label=f"h{i}", node_type=NodeType.HOST) for i in range(8)]
    root = HierarchyNode(
        id="root",
        label="r",
        node_type=NodeType.CONTAINER,
        children=leaves,
    )
    tree = TopologyTree(root=root)
    layout = AdaptiveLayoutAlgorithm()
    with patch.object(layout, "_leaf_cell_width", wraps=layout._leaf_cell_width) as wrapped:
        layout.compute(tree, _caps())
    # Upper bound: 8 leaves × 8 root_cols × 2 phases at the winning icon_size.
    # The cache prevents redundant calls across icon_sizes.
    assert wrapped.call_count <= 8 * 8 * 2


def test_padding_by_depth_outer_padding_larger_than_inner() -> None:
    """With padding_by_depth=[40, 16], the root's children sit further from
    each other than the deeper containers' children."""
    inner1 = HierarchyNode(id="i1", label="i1", node_type=NodeType.HOST)
    inner2 = HierarchyNode(id="i2", label="i2", node_type=NodeType.HOST)
    block_a = HierarchyNode(
        id="a",
        label="A",
        node_type=NodeType.CONTAINER,
        children=[inner1, inner2],
    )
    outer1 = HierarchyNode(id="o1", label="o1", node_type=NodeType.HOST)
    root = HierarchyNode(
        id="root",
        label="r",
        node_type=NodeType.CONTAINER,
        children=[block_a, outer1],
    )
    tree = TopologyTree(root=root)
    layout = AdaptiveLayoutAlgorithm(
        padding_by_depth=[40, 16], host_size=24, canvas_strategy="fit_to_content"
    )
    result = layout.compute(tree, _caps())
    out_block_a = _by_id(result.tree.root, "a")
    out_root = result.tree.root
    out_inner1 = _by_id(result.tree.root, "i1")
    assert out_block_a.geometry is not None and out_root.geometry is not None
    assert out_inner1.geometry is not None
    # Root (depth 0) uses padding 40; block_a (depth 1) uses padding 16.
    gap_root_to_block = out_block_a.geometry.x - out_root.geometry.x
    gap_block_to_inner = out_inner1.geometry.x - out_block_a.geometry.x
    assert gap_root_to_block > gap_block_to_inner


def test_padding_by_depth_clamps_for_deeper_levels() -> None:
    """A 4-level-deep tree with only 2 padding entries must not IndexError."""
    leaf = HierarchyNode(id="l", label="l", node_type=NodeType.HOST)
    l3 = HierarchyNode(id="l3", label="l3", node_type=NodeType.CONTAINER, children=[leaf])
    l2 = HierarchyNode(id="l2", label="l2", node_type=NodeType.CONTAINER, children=[l3])
    l1 = HierarchyNode(id="l1", label="l1", node_type=NodeType.CONTAINER, children=[l2])
    root = HierarchyNode(id="root", label="r", node_type=NodeType.CONTAINER, children=[l1])
    tree = TopologyTree(root=root)
    layout = AdaptiveLayoutAlgorithm(
        padding_by_depth=[40, 30], host_size=24, canvas_strategy="fit_to_content"
    )
    result = layout.compute(tree, _caps())
    out_leaf = _by_id(result.tree.root, "l")
    assert out_leaf.geometry is not None


def test_doubling_font_char_px_doubles_label_width() -> None:
    """Doubling caps.font_char_px increases the leaf cell width when the
    label is the dominant dimension (i.e., longer than host_size). Effect is
    observed on the parent container width because the leaf cell width
    propagates into grid sizing."""
    long_label = "a" * 50  # forces label-width > host_size at small sizes
    leaf = HierarchyNode(id="l", label=long_label, node_type=NodeType.HOST)
    root = HierarchyNode(id="root", label="r", node_type=NodeType.CONTAINER, children=[leaf])
    layout = AdaptiveLayoutAlgorithm(host_size=24, canvas_strategy="fit_to_content")

    caps_5 = RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=500,
        supports_dynamic_metrics=True,
        supports_explicit_layout=True,
        font_char_px=5,
    )
    result_5 = layout.compute(TopologyTree(root=root), capabilities=caps_5)
    assert result_5.tree.root.geometry is not None
    w_5 = result_5.tree.root.geometry.width

    leaf2 = HierarchyNode(id="l", label=long_label, node_type=NodeType.HOST)
    root2 = HierarchyNode(id="root", label="r", node_type=NodeType.CONTAINER, children=[leaf2])
    caps_10 = RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=500,
        supports_dynamic_metrics=True,
        supports_explicit_layout=True,
        font_char_px=10,
    )
    result_10 = layout.compute(TopologyTree(root=root2), capabilities=caps_10)
    assert result_10.tree.root.geometry is not None
    w_10 = result_10.tree.root.geometry.width

    assert w_10 > w_5


def test_node_with_hint_bottom_placed_below_regular_children() -> None:
    """A non-gateway HOST node with geometry_hint='bottom' must be placed at
    the bottom of its parent, regardless of node_type."""
    regular = HierarchyNode(id="r1", label="r1", node_type=NodeType.HOST, metadata=NodeMetadata())
    edge = HierarchyNode(
        id="e1",
        label="e1",
        node_type=NodeType.HOST,
        metadata=NodeMetadata(geometry_hint="bottom"),
    )
    root = HierarchyNode(
        id="root",
        label="r",
        node_type=NodeType.CONTAINER,
        children=[regular, edge],
    )
    tree = TopologyTree(root=root)
    result = AdaptiveLayoutAlgorithm(host_size=48, canvas_strategy="fit_to_content").compute(
        tree, _caps()
    )
    out_regular = _by_id(result.tree.root, "r1")
    out_edge = _by_id(result.tree.root, "e1")
    assert out_regular.geometry is not None and out_edge.geometry is not None
    assert out_edge.geometry.y > out_regular.geometry.y


# --- Hypothesis property tests for nested-container layout ----------------


def _label_strategy() -> st.SearchStrategy[str]:
    return st.text(
        alphabet=string.ascii_letters + string.digits + "-_",
        min_size=1,
        max_size=8,
    )


def _leaf_strategy() -> st.SearchStrategy[HierarchyNode]:
    return _label_strategy().map(
        lambda s: HierarchyNode(id=f"h:{s}", label=s, node_type=NodeType.HOST)
    )


def _container_strategy(depth: int) -> st.SearchStrategy[HierarchyNode]:
    if depth == 0:
        children_strategy: st.SearchStrategy[list[HierarchyNode]] = st.lists(
            _leaf_strategy(), min_size=1, max_size=4
        )
    else:
        children_strategy = st.lists(
            st.one_of(_leaf_strategy(), _container_strategy(depth - 1)),
            min_size=1,
            max_size=3,
        )
    return st.tuples(_label_strategy(), children_strategy).map(
        lambda t: HierarchyNode(
            id=f"c:{t[0]}",
            label=t[0],
            node_type=NodeType.CONTAINER,
            children=t[1],
        )
    )


def _renumber_ids(root: HierarchyNode) -> None:
    """Hypothesis-generated trees may produce duplicate ids; layout indexes
    by id, so we renumber every node to be unique before computing layout."""
    counter = [0]

    def _walk_renumber(node: HierarchyNode) -> None:
        counter[0] += 1
        node.id = f"{node.id}#{counter[0]}"
        for child in node.children:
            _walk_renumber(child)

    _walk_renumber(root)


def _walk_all(node: HierarchyNode) -> Iterator[HierarchyNode]:
    yield node
    for child in node.children:
        yield from _walk_all(child)


def _rects_overlap(a: Geometry, b: Geometry) -> bool:
    return not (
        a.x + a.width <= b.x
        or b.x + b.width <= a.x
        or a.y + a.height <= b.y
        or b.y + b.height <= a.y
    )


@settings(max_examples=15, deadline=None)
@given(_container_strategy(depth=3))
def test_layout_no_overlap_among_leaves(root: HierarchyNode) -> None:
    """No two leaf geometries overlap, regardless of nesting structure."""
    _renumber_ids(root)
    layout = AdaptiveLayoutAlgorithm(host_size=24, canvas_strategy="fit_to_content")
    result = layout.compute(TopologyTree(root=root), _caps())
    leaves = [
        n
        for n in _walk_all(result.tree.root)
        if n.node_type == NodeType.HOST and n.geometry is not None
    ]
    for i, a in enumerate(leaves):
        for b in leaves[i + 1 :]:
            assert a.geometry is not None and b.geometry is not None
            assert not _rects_overlap(a.geometry, b.geometry), (a.id, b.id)


def test_spread_for_lanes_uses_all_descendants_for_canvas_extent() -> None:
    """When _spread_for_lanes shifts container descendants rightward, the
    canvas width should reflect the rightmost descendant, not just direct
    children of root.

    Regression: previously _spread_for_lanes computed extent from
    root.children only, understating the rightmost cell when nested
    container layouts had been spread.
    """
    hosts = [
        HierarchyNode(
            id=f"h{i}",
            label=f"H{i}",
            node_type=NodeType.HOST,
            metadata=NodeMetadata(kind="host", applied_rules=[]),
        )
        for i in range(5)
    ]
    container = HierarchyNode(
        id="c1",
        label="Cluster",
        node_type=NodeType.CONTAINER,
        children=hosts,
        metadata=NodeMetadata(kind="container", applied_rules=[]),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[container],
        metadata=NodeMetadata(kind="container", applied_rules=[]),
    )
    tree = TopologyTree(root=root, links=[])
    caps = RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=False,
        supports_explicit_layout=True,
    )

    layout = AdaptiveLayoutAlgorithm(
        lane_strategy="reserved",
        canvas_strategy="fit_to_content",
    )
    result = layout.compute(tree, caps)

    def rightmost(n: HierarchyNode) -> int:
        if n.geometry is None:
            return 0
        own = n.geometry.x + n.geometry.width
        child_max = max((rightmost(c) for c in n.children), default=0)
        return max(own, child_max)

    expected_min_width = rightmost(result.tree.root)
    assert result.canvas.width >= expected_min_width, (
        f"canvas width {result.canvas.width} < rightmost descendant {expected_min_width}; "
        "spread_for_lanes lost a descendant"
    )


@settings(max_examples=15, deadline=None)
@given(_container_strategy(depth=3))
def test_layout_children_inside_parent(root: HierarchyNode) -> None:
    """Every child's geometry rectangle fits inside its parent's geometry."""
    _renumber_ids(root)
    layout = AdaptiveLayoutAlgorithm(host_size=24, canvas_strategy="fit_to_content")
    result = layout.compute(TopologyTree(root=root), _caps())

    def _check(parent: HierarchyNode) -> None:
        if parent.geometry is None:
            return
        for child in parent.children:
            if child.geometry is None:
                continue
            assert child.geometry.x >= parent.geometry.x
            assert child.geometry.y >= parent.geometry.y
            assert (
                child.geometry.x + child.geometry.width <= parent.geometry.x + parent.geometry.width
            )
            assert (
                child.geometry.y + child.geometry.height
                <= parent.geometry.y + parent.geometry.height
            )
            _check(child)

    _check(result.tree.root)


def _assert_host_labels_inside_parents(
    result: LayoutResult,
    caps: RendererCapabilities,
) -> None:
    """Assert that every host-label rect fits inside its nearest-ancestor container.

    Shared helper for the label-spillover property tests so multiple padding
    regimes can reuse the same assertion logic without duplication.
    """
    from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder

    sg = ScoringGeometryBuilder(caps).build(result)

    # Map node_id -> geometry for every non-root container.
    container_by_id: dict[str, Geometry] = {}

    def _collect_containers(node: HierarchyNode) -> None:
        if node.node_type == NodeType.CONTAINER and node.geometry is not None and node.id != "root":
            container_by_id[node.id] = node.geometry
        for c in node.children:
            _collect_containers(c)

    _collect_containers(result.tree.root)

    # Map each node to its nearest-ancestor container id.
    parent_of: dict[str, str] = {}

    def _walk_parents(node: HierarchyNode, parent_id: str | None) -> None:
        if parent_id is not None:
            parent_of[node.id] = parent_id
        next_parent = node.id if node.node_type == NodeType.CONTAINER else parent_id
        for c in node.children:
            _walk_parents(c, next_parent)

    _walk_parents(result.tree.root, None)

    for label in sg.label_rects:
        if label.kind != "host_label":
            continue
        ancestor_id = parent_of.get(label.owner_id)
        if ancestor_id is None or ancestor_id not in container_by_id:
            continue
        ancestor = container_by_id[ancestor_id]
        assert label.rect.y + label.rect.height <= ancestor.y + ancestor.height, (
            f"Label of {label.owner_id} spills below container {ancestor_id}: "
            f"label_bottom={label.rect.y + label.rect.height} > "
            f"container_bottom={ancestor.y + ancestor.height}"
        )


@settings(max_examples=15, deadline=None)
@given(_container_strategy(depth=3))
def test_host_label_rects_inside_parent(root: HierarchyNode) -> None:
    """Every host-label rect (icon-position + label band) must fit
    inside its nearest-ancestor container's geometry.

    Uses a small padding (16 px) to ensure the 64 px label band exceeds
    2*padding=32 — the regime where the bug originally manifested and is most
    likely to regress.  With the default padding=56 the extra buffer happens
    to absorb the label band, masking the root cause; with padding=16 the
    spillover is directly observable.  This test is the primary regression
    marker for the inner_h label-band fix.

    See also: test_host_label_rects_inside_parent_default_padding which pins
    the same invariant at the default padding to catch future regressions that
    only manifest at the standard configuration.
    """
    _renumber_ids(root)
    caps = _caps()
    result = AdaptiveLayoutAlgorithm(
        host_size=24,
        padding=16,
        min_container_height=0,
        canvas_strategy="fit_to_content",
    ).compute(TopologyTree(root=root), caps)
    _assert_host_labels_inside_parents(result, caps)


@settings(max_examples=15, deadline=None)
@given(_container_strategy(depth=3))
def test_host_label_rects_inside_parent_default_padding(root: HierarchyNode) -> None:
    """Every host-label rect must fit inside its nearest-ancestor container
    even at the default padding=56.

    At default padding, 2*padding=112 > 64 px label band, so the bug was
    historically masked — the fix is still required for correctness and a
    future regression could silently break the invariant without this test.
    This companion test to test_host_label_rects_inside_parent ensures the
    invariant is permanently pinned across the full standard configuration.
    """
    _renumber_ids(root)
    caps = _caps()
    result = AdaptiveLayoutAlgorithm(
        canvas_strategy="fit_to_content",
    ).compute(TopologyTree(root=root), caps)
    _assert_host_labels_inside_parents(result, caps)
