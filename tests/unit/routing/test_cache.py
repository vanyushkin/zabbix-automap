"""Tests for the routing-decision cache."""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from pathlib import Path

import pytest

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
from zabbix_automap.routing._cache import (
    compute_routing_hash,
    load_polylines,
    save_polylines,
)
from zabbix_automap.routing.astar import AStarRoutingStrategy


def _layout(*, host_x: int = 40, link_label: str = "test") -> LayoutResult:
    a = HierarchyNode(
        id="a",
        label="A",
        node_type=NodeType.HOST,
        geometry=Geometry(x=host_x, y=80, width=24, height=24),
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
        label_override=link_label,
        applied_rules=[],
    )
    tree = TopologyTree(root=root, links=[link])
    return LayoutResult(
        tree=tree,
        canvas=Geometry(x=0, y=0, width=400, height=300),
        icon_size=24,
        scale=1.0,
    )


def test_compute_hash_stable_on_same_input() -> None:
    layout = _layout()
    h1 = compute_routing_hash(layout, strategy=AStarRoutingStrategy())
    h2 = compute_routing_hash(layout, strategy=AStarRoutingStrategy())
    assert h1 == h2


def test_compute_hash_changes_when_strategy_changes() -> None:
    """Different strategy classes must yield different hashes.

    The class name is part of the strategy signature, so even if two
    strategies happen to share dataclass field names with identical
    values, the class name distinguishes them.
    """

    @dataclasses.dataclass
    class _OtherStrategy:
        cell_size_ratio: int = 8
        bend_penalty: int = 2
        crossing_penalty: int = 10
        max_search_iters: int = 50_000
        use_cache: bool = True
        name: str = "other"

        def route(self, layout: LayoutResult) -> LayoutResult:
            """Stub for Protocol parity."""
            return layout

        def route_subset(
            self,
            layout: LayoutResult,
            links: Sequence[TopologyLink],
        ) -> LayoutResult:
            """Stub for Protocol parity."""
            del links
            return layout

    layout = _layout()
    h_astar = compute_routing_hash(layout, strategy=AStarRoutingStrategy())
    h_other = compute_routing_hash(layout, strategy=_OtherStrategy())
    assert h_astar != h_other


def test_compute_hash_changes_when_geometry_changes() -> None:
    layout_a = _layout(host_x=40)
    layout_b = _layout(host_x=80)
    assert compute_routing_hash(layout_a, strategy=AStarRoutingStrategy()) != compute_routing_hash(
        layout_b, strategy=AStarRoutingStrategy()
    )


def test_compute_hash_changes_when_link_label_changes() -> None:
    layout_a = _layout(link_label="alpha")
    layout_b = _layout(link_label="beta")
    assert compute_routing_hash(layout_a, strategy=AStarRoutingStrategy()) != compute_routing_hash(
        layout_b, strategy=AStarRoutingStrategy()
    )


def test_save_load_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZABBIX_AUTOMAP_CACHE_DIR", str(tmp_path))
    h = "abc123"
    polylines = {"link-1": [(1, 1), (2, 1), (2, 5)], "link-2": [(0, 0), (10, 0)]}
    save_polylines(h, polylines)
    loaded = load_polylines(h)
    assert loaded == polylines


def test_load_returns_none_on_miss(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZABBIX_AUTOMAP_CACHE_DIR", str(tmp_path))
    assert load_polylines("nonexistent-hash") is None


def test_load_returns_none_on_corrupt_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ZABBIX_AUTOMAP_CACHE_DIR", str(tmp_path))
    (tmp_path / "broken.json").write_text("{not valid json", encoding="utf-8")
    assert load_polylines("broken") is None


def test_save_creates_cache_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """save_polylines should create the cache dir if it doesn't exist."""
    cache_path = tmp_path / "nested" / "deep" / "cache"
    monkeypatch.setenv("ZABBIX_AUTOMAP_CACHE_DIR", str(cache_path))
    save_polylines("h1", {"l": [(0, 0)]})
    assert (cache_path / "h1.json").exists()


def test_cache_key_busts_on_param_change() -> None:
    """F-3 fix: routing-cache key now includes strategy params.

    ``compute_routing_hash`` accepts the strategy instance and folds its
    ``@dataclass`` fields into the hash so calibration sweeps and the
    iterative-layout-search rounds that vary tuning knobs no longer
    read each other's stale cached waypoints.
    """
    layout = _layout()
    # Instances differ only in cell_size_ratio. After F-3 the hash
    # widens to include dataclass fields, so the keys must diverge.
    a = AStarRoutingStrategy(cell_size_ratio=4, use_cache=True)
    b = AStarRoutingStrategy(cell_size_ratio=8, use_cache=True)

    key_a = compute_routing_hash(layout, strategy=a)
    key_b = compute_routing_hash(layout, strategy=b)

    assert key_a != key_b, (
        "Cache key collapsed across cell_size_ratio change; "
        "tuning runs would read each other's stale waypoints."
    )


def test_cache_key_invariant_under_use_cache_toggle() -> None:
    """Toggling ``use_cache`` must NOT change the hash.

    ``use_cache`` is an opt-in flag for the cache itself, not a routing
    parameter. Including it in the hash would mean enabling/disabling
    the cache produces different keys, defeating cache reuse across
    runs that just toggle the flag.
    """
    layout = _layout()
    on = AStarRoutingStrategy(use_cache=True)
    off = AStarRoutingStrategy(use_cache=False)

    assert compute_routing_hash(layout, strategy=on) == compute_routing_hash(layout, strategy=off)


def test_cache_key_busts_on_bend_penalty_change() -> None:
    """All routing knobs (not just cell_size_ratio) must bust the cache."""
    layout = _layout()
    a = AStarRoutingStrategy(bend_penalty=2)
    b = AStarRoutingStrategy(bend_penalty=5)

    assert compute_routing_hash(layout, strategy=a) != compute_routing_hash(layout, strategy=b)


def test_cache_key_handles_non_dataclass_strategy() -> None:
    """Non-dataclass strategies (e.g. LaneTrack, GapFill) still produce
    a stable hash, distinguished by class name."""

    class _PlainStrategyA:
        name = "plain_a"

        def route(self, layout: LayoutResult) -> LayoutResult:
            """Stub for Protocol parity."""
            return layout

        def route_subset(
            self,
            layout: LayoutResult,
            links: Sequence[TopologyLink],
        ) -> LayoutResult:
            """Stub for Protocol parity."""
            del links
            return layout

    class _PlainStrategyB:
        name = "plain_b"

        def route(self, layout: LayoutResult) -> LayoutResult:
            """Stub for Protocol parity."""
            return layout

        def route_subset(
            self,
            layout: LayoutResult,
            links: Sequence[TopologyLink],
        ) -> LayoutResult:
            """Stub for Protocol parity."""
            del links
            return layout

    layout = _layout()
    h_a = compute_routing_hash(layout, strategy=_PlainStrategyA())
    h_b = compute_routing_hash(layout, strategy=_PlainStrategyB())
    # Stable for same class
    assert compute_routing_hash(layout, strategy=_PlainStrategyA()) == h_a
    # Different across classes
    assert h_a != h_b
