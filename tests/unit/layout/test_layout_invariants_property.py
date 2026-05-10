"""Phase I2: Hypothesis property tests for layout invariants.

Universal invariants over randomly-generated topology trees. Catches
edge cases that hand-crafted canonical fixtures don't reach.

Three invariants:
1. Every child rect is inside its direct parent rect.
2. No two host icons (leaf-type nodes) overlap.
3. Canvas dimensions equal root dimensions in fit_to_content mode.
"""

from __future__ import annotations

import string
from collections.abc import Iterator

from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.strategies import DrawFn, composite

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm

# Leaf node types that carry a single icon (not a container rectangle).
# Excludes WAYPOINT (injected by routing post-layout) and REFERENCE
# (post-build synthesis) — neither should appear in generator-produced trees.
_LEAF_TYPES: frozenset[NodeType] = frozenset(
    {
        NodeType.HOST,
        NodeType.GATEWAY,
        NodeType.INTERNET,
        NodeType.LOCALNET,
    }
)


def _stub_capabilities() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=False,
        supports_explicit_layout=True,
    )


def _layout() -> AdaptiveLayoutAlgorithm:
    return AdaptiveLayoutAlgorithm(
        host_size=24,
        canvas_strategy="fit_to_content",
    )


# ── Unique-ID helpers ────────────────────────────────────────────────────────


def _renumber_ids(root: HierarchyNode) -> None:
    """Hypothesis-generated trees can produce duplicate ids; layout indexes
    by id, so we renumber every node to ensure uniqueness before computing."""
    counter = [0]

    def _walk(node: HierarchyNode) -> None:
        counter[0] += 1
        node.id = f"{node.id}#{counter[0]}"
        for child in node.children:
            _walk(child)

    _walk(root)


# ── Tree generation strategy ─────────────────────────────────────────────────


def _label_strategy() -> st.SearchStrategy[str]:
    return st.text(
        alphabet=string.ascii_letters + string.digits + "-_",
        min_size=1,
        max_size=8,
    )


def _make_leaf(draw: DrawFn, *, label: str) -> HierarchyNode:
    """Create a leaf node of a random leaf type."""
    leaf_type = draw(
        st.sampled_from([NodeType.HOST, NodeType.GATEWAY, NodeType.INTERNET, NodeType.LOCALNET])
    )
    return HierarchyNode(
        id=label,
        label=label,
        node_type=leaf_type,
        children=[],
        metadata=NodeMetadata(),
    )


def _make_container(draw: DrawFn, *, label: str, depth: int) -> HierarchyNode:
    """Recursively create a container node.  At depth >= 3 degrade to a leaf."""
    if depth >= 3:
        return _make_leaf(draw, label=label)
    n = draw(st.integers(min_value=1, max_value=3))
    children: list[HierarchyNode] = []
    for i in range(n):
        # At depth 2 always emit a leaf to keep tree size bounded.
        if depth == 2 or draw(st.booleans()):
            children.append(_make_leaf(draw, label=f"{label}-lf{i}"))
        else:
            children.append(_make_container(draw, label=f"{label}-sub{i}", depth=depth + 1))
    return HierarchyNode(
        id=label,
        label=label,
        node_type=NodeType.CONTAINER,
        children=children,
        metadata=NodeMetadata(),
    )


@composite
def topology_tree_strategy(draw: DrawFn) -> TopologyTree:
    """Generate a small, well-formed topology tree.

    Constraints:
    - depth: 1–3 levels below root
    - branching: 1–4 children per container at the root level; 1–3 deeper
    - leaf types: HOST, GATEWAY, INTERNET, LOCALNET
    - root is always a CONTAINER

    Keeps trees small (≤ ~20 nodes) to bound test time.
    """
    root_n = draw(st.integers(min_value=1, max_value=4))
    children: list[HierarchyNode] = []
    for i in range(root_n):
        # ~25% chance of a direct leaf child; 75% nested container.
        is_leaf = draw(st.booleans()) and draw(st.booleans())
        if is_leaf:
            children.append(_make_leaf(draw, label=f"leaf{i}"))
        else:
            children.append(_make_container(draw, label=f"sub{i}", depth=1))

    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=children,
        metadata=NodeMetadata(),
    )
    _renumber_ids(root)
    return TopologyTree(root=root, links=[])


# ── Shared walk helpers ──────────────────────────────────────────────────────


def _walk_all(node: HierarchyNode) -> Iterator[HierarchyNode]:
    yield node
    for child in node.children:
        yield from _walk_all(child)


# ── Invariant 1: every child rect is inside its direct parent rect ────────────


@given(tree=topology_tree_strategy())
@settings(max_examples=50, deadline=2000)
def test_every_child_inside_parent(tree: TopologyTree) -> None:
    """For any topology tree, after layout, every child's geometry must be
    inside its direct parent's geometry (or equal, never extending past).

    Catches regressions like the (suspected, since debunked) Phase G overflow
    bug.  The invariant is checked at every parent-child pair, not just the
    top level, so deeply nested overflows are caught too.
    """
    result = _layout().compute(tree, _stub_capabilities())

    def _walk(node: HierarchyNode) -> None:
        if node.geometry is None:
            return
        for child in node.children:
            if child.geometry is None:
                continue
            cx = child.geometry.x
            cy = child.geometry.y
            cr = cx + child.geometry.width
            cb = cy + child.geometry.height
            px = node.geometry.x
            py = node.geometry.y
            pr = px + node.geometry.width
            pb = py + node.geometry.height
            assert cx >= px, f"{child.label}: child.x {cx} < parent.x {px}"
            assert cy >= py, f"{child.label}: child.y {cy} < parent.y {py}"
            assert cr <= pr, f"{child.label}: child.right {cr} > parent.right {pr}"
            assert cb <= pb, f"{child.label}: child.bottom {cb} > parent.bottom {pb}"
            _walk(child)

    _walk(result.tree.root)


# ── Invariant 2: no two leaf icons overlap ────────────────────────────────────


@given(tree=topology_tree_strategy())
@settings(max_examples=50, deadline=2000)
def test_no_two_host_icons_overlap(tree: TopologyTree) -> None:
    """Leaf icons (HOST / GATEWAY / INTERNET / LOCALNET) must not overlap.

    A 1 px gap is not required — touching edges (ox * oy == 0) is acceptable.
    Any positive-area intersection is a layout bug.

    Catches density/scaling regressions where the algorithm would compress
    icons into each other.
    """
    result = _layout().compute(tree, _stub_capabilities())

    leaf_geoms: list[tuple[str, Geometry]] = []

    def _collect(node: HierarchyNode) -> None:
        if node.node_type in _LEAF_TYPES and node.geometry is not None:
            leaf_geoms.append((node.id, node.geometry))
        for child in node.children:
            _collect(child)

    _collect(result.tree.root)

    for i, (id_a, a) in enumerate(leaf_geoms):
        for id_b, b in leaf_geoms[i + 1 :]:
            ax, ay = a.x, a.y
            ar, ab_bot = ax + a.width, ay + a.height
            bx, by = b.x, b.y
            br, bb = bx + b.width, by + b.height
            ox = max(0, min(ar, br) - max(ax, bx))
            oy = max(0, min(ab_bot, bb) - max(ay, by))
            assert ox * oy == 0, (
                f"icons overlap by {ox}x{oy}: "
                f"{id_a}=({ax},{ay}+{a.width}x{a.height}), "
                f"{id_b}=({bx},{by}+{b.width}x{b.height})"
            )


# ── Invariant 3: canvas == root in fit_to_content mode ───────────────────────


@given(tree=topology_tree_strategy())
@settings(max_examples=50, deadline=2000)
def test_canvas_consistent_with_root_in_fit_to_content(tree: TopologyTree) -> None:
    """In fit_to_content mode, canvas dimensions equal root dimensions.

    The root node IS the canvas — no padding or scaling is applied beyond
    what the algorithm places inside the root rectangle.  A mismatch means
    the canvas is being mis-calculated (e.g. ignored reserved-lane spread or
    stale geometry from a previous pass).
    """
    result = _layout().compute(tree, _stub_capabilities())
    root_geom = result.tree.root.geometry
    if root_geom is None:
        return  # degenerate tree with no geometry — not our concern here
    assert result.canvas.width == root_geom.width, (
        f"canvas.width {result.canvas.width} != root.width {root_geom.width}"
    )
    assert result.canvas.height == root_geom.height, (
        f"canvas.height {result.canvas.height} != root.height {root_geom.height}"
    )
