"""Tests for ScoringGeometryBuilder and _label_band_for helpers."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from zabbix_automap.contracts import NodeType
from zabbix_automap.contracts.render import RendererCapabilities
from zabbix_automap.layout.scoring_builder import _label_band_for

_DEFAULT_CAPS = RendererCapabilities(
    supports_nested_maps=True,
    supports_link_labels=True,
    supports_macros_in_labels=True,
    max_elements_per_map=None,
    supports_dynamic_metrics=True,
    supports_explicit_layout=True,
)


def _caps(**overrides: Any) -> RendererCapabilities:
    """Return a ``RendererCapabilities`` with sensible defaults and any overrides."""
    return dataclasses.replace(_DEFAULT_CAPS, **overrides)


_CAPS_ZERO = _caps(max_visible_trigger_rows=0)


@pytest.mark.parametrize("n_rows", [0, 1, 3, 5])
def test_host_label_band_scales_linearly_with_trigger_rows(n_rows: int) -> None:
    """HOST band grows by exactly n_rows * line_h relative to the zero-row baseline."""
    caps_n = _caps(max_visible_trigger_rows=n_rows)
    band_zero = _label_band_for(NodeType.HOST, _CAPS_ZERO)
    band_n = _label_band_for(NodeType.HOST, caps_n)
    line_h = _CAPS_ZERO.font_char_px * 2
    assert band_n - band_zero == n_rows * line_h, (
        f"n_rows={n_rows}: expected delta {n_rows * line_h} px, got {band_n - band_zero}"
    )


def test_only_host_band_grows_with_trigger_rows() -> None:
    """GATEWAY / INTERNET / LOCALNET / REFERENCE bands must not change with trigger rows."""
    caps_many = _caps(max_visible_trigger_rows=10)
    for nt in (NodeType.GATEWAY, NodeType.INTERNET, NodeType.LOCALNET, NodeType.REFERENCE):
        assert _label_band_for(nt, _CAPS_ZERO) == _label_band_for(nt, caps_many), (
            f"{nt}: trigger row should NOT affect non-HOST bands"
        )


def test_container_label_rect_spans_full_container_width() -> None:
    """Container-label rect width matches the container geometry width,
    not just len(text) * font_char_px — Zabbix renders the title across
    the entire top band."""
    from zabbix_automap.contracts import Geometry, HierarchyNode, NodeMetadata
    from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder

    builder = ScoringGeometryBuilder(_caps())
    container = HierarchyNode(
        id="c1",
        label="X",
        node_type=NodeType.CONTAINER,
        children=[],
        metadata=NodeMetadata(),
        geometry=Geometry(x=10, y=20, width=500, height=300),
    )
    label = builder._container_label(container)
    assert label.rect.width == 500
    assert label.rect.x == 10
    # G1: height must be the title band only — NOT the full container height.
    # Full-height rect caused container_label_overlap to dominate score at
    # 88-89% because every segment through the container body was counted.
    assert label.rect.height == _caps().container_label_px, (
        f"container_label height should be {_caps().container_label_px} px "
        f"(title band only), not {label.rect.height} (full container height would be 300)"
    )
    assert label.rect.height < 300, "rect must not span full container height"
