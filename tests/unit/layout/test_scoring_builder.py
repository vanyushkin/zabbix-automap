"""Tests for ScoringGeometryBuilder and _label_band_for helpers."""

from __future__ import annotations

from zabbix_automap.contracts import NodeType
from zabbix_automap.contracts.render import RendererCapabilities
from zabbix_automap.layout.scoring_builder import _label_band_for


def test_host_label_band_includes_trigger_row() -> None:
    """Host label band reserves space for max_visible_trigger_rows."""
    caps_no_trigger = RendererCapabilities(
        supports_nested_maps=True,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=True,
        supports_explicit_layout=True,
        max_visible_trigger_rows=0,
    )
    caps_one_trigger = RendererCapabilities(
        supports_nested_maps=True,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=True,
        supports_explicit_layout=True,
        max_visible_trigger_rows=1,
    )
    band_zero = _label_band_for(NodeType.HOST, caps_no_trigger)
    band_one = _label_band_for(NodeType.HOST, caps_one_trigger)

    assert band_one > band_zero
    assert band_one - band_zero == caps_no_trigger.font_char_px * 2  # one line ≈ 12 px
