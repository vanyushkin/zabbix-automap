"""Tests for the routing-decision cache."""

from __future__ import annotations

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
    h1 = compute_routing_hash(layout, strategy_name="astar")
    h2 = compute_routing_hash(layout, strategy_name="astar")
    assert h1 == h2


def test_compute_hash_changes_when_strategy_changes() -> None:
    layout = _layout()
    h_astar = compute_routing_hash(layout, strategy_name="astar")
    h_lane = compute_routing_hash(layout, strategy_name="lane_track")
    assert h_astar != h_lane


def test_compute_hash_changes_when_geometry_changes() -> None:
    layout_a = _layout(host_x=40)
    layout_b = _layout(host_x=80)
    assert compute_routing_hash(layout_a, strategy_name="astar") != compute_routing_hash(
        layout_b, strategy_name="astar"
    )


def test_compute_hash_changes_when_link_label_changes() -> None:
    layout_a = _layout(link_label="alpha")
    layout_b = _layout(link_label="beta")
    assert compute_routing_hash(layout_a, strategy_name="astar") != compute_routing_hash(
        layout_b, strategy_name="astar"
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
