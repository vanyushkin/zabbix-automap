"""F-3 reproducer: routing-cache key must include strategy params.

The current ``compute_routing_hash`` API takes only ``strategy_name`` (a
string like ``"astar"``) and the layout. It ignores per-instance tuning
parameters such as ``cell_size_ratio``, ``bend_penalty``, and
``crossing_penalty``. As a result, calibration sweeps and the
iterative-layout-search rounds that vary those knobs read each other's
stale cached waypoints, silently nullifying the experiment.

This test reproduces the bug by routing the same layout with two
``AStarRoutingStrategy`` instances that differ only in
``cell_size_ratio`` and asserting that their cache keys differ. Today
the keys collide; Task 5 will widen the hash inputs to fix it.
"""

from __future__ import annotations

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LabelPlacement,
    LayoutResult,
    NodeMetadata,
    NodeType,
    TopologyLink,
    TopologyTree,
)
from zabbix_automap.routing._cache import compute_routing_hash
from zabbix_automap.routing.astar import AStarRoutingStrategy


def _layout() -> LayoutResult:
    a = HierarchyNode(
        id="a",
        label="A",
        node_type=NodeType.HOST,
        geometry=Geometry(x=40, y=80, width=24, height=24),
        metadata=NodeMetadata(kind="host", applied_rules=[]),
    )
    b = HierarchyNode(
        id="b",
        label="B",
        node_type=NodeType.HOST,
        geometry=Geometry(x=240, y=80, width=24, height=24),
        metadata=NodeMetadata(kind="host", applied_rules=[]),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[a, b],
        metadata=NodeMetadata(kind="container", applied_rules=[]),
    )
    link = TopologyLink(
        source_id="a",
        target_id="b",
        lca_node_id="root",
        in_metric=None,
        out_metric=None,
        label_placement=LabelPlacement.LINK_LINE,
        label_override="test",
        applied_rules=[],
    )
    return LayoutResult(
        tree=TopologyTree(root=root, links=[link]),
        canvas=Geometry(x=0, y=0, width=400, height=300),
        icon_size=24,
        scale=1.0,
    )


def test_cache_key_busts_on_param_change() -> None:
    """Two AStarRoutingStrategy instances with different cell_size_ratio
    must produce different cache keys, otherwise calibration sweeps and
    iterative-search rounds will read stale waypoints."""
    layout = _layout()
    a = AStarRoutingStrategy(cell_size_ratio=4, use_cache=True)
    b = AStarRoutingStrategy(cell_size_ratio=8, use_cache=True)

    # Today's API only hashes the strategy name string, so both calls
    # collapse onto the same key. Task 5 will widen the inputs (e.g. by
    # taking the strategy instance) so this assertion holds.
    key_a = compute_routing_hash(layout, strategy_name=a.name)
    key_b = compute_routing_hash(layout, strategy_name=b.name)

    assert key_a != key_b, (
        "Cache key collapsed across cell_size_ratio change; "
        "tuning runs would read each other's stale waypoints."
    )
