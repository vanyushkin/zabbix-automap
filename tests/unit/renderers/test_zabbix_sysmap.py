"""Unit tests for ZabbixSysmapRenderer behavior that doesn't require live Zabbix.

The full API contract is verified in tests/integration/test_zabbix_renderer.py.
Unit tests here cover input validation and capabilities reporting.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LayoutResult,
    MapDescriptor,
    NodeType,
    RenderPlan,
    TopologyTree,
)
from zabbix_automap.renderers.base import MapRenderer
from zabbix_automap.renderers.zabbix_sysmap import RenderError, ZabbixSysmapRenderer


def _plan(name: str) -> RenderPlan:
    tree = TopologyTree(
        root=HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER)
    )
    layout = LayoutResult(
        tree=tree,
        canvas=Geometry(x=0, y=0, width=400, height=300),
        icon_size=48,
        scale=1.0,
    )
    return RenderPlan(
        descriptor=MapDescriptor(
            name=name,
            dimensions=Geometry(x=0, y=0, width=400, height=300),
            automap_marker="[automap-managed]",
        ),
        layout=layout,
    )


def test_implements_protocol() -> None:
    zapi = MagicMock()
    renderer = ZabbixSysmapRenderer(zapi=zapi)
    assert isinstance(renderer, MapRenderer)


def test_render_rejects_name_without_prefix() -> None:
    zapi = MagicMock()
    renderer = ZabbixSysmapRenderer(zapi=zapi, automap_name_prefix="automap-")

    with pytest.raises(RenderError, match="must start with prefix"):
        renderer.render(_plan("user-named-map"))

    zapi.map.create.assert_not_called()
    zapi.map.update.assert_not_called()


def test_render_with_correct_prefix_proceeds() -> None:
    zapi = MagicMock()
    zapi.map.get.return_value = []  # no existing map → create path
    zapi.map.create.return_value = {"sysmapids": ["42"]}
    renderer = ZabbixSysmapRenderer(zapi=zapi, automap_name_prefix="automap-")

    result = renderer.render(_plan("automap-test"))

    assert result.target_id == "42"
    zapi.map.create.assert_called_once()


def test_render_existing_map_updates_in_place() -> None:
    zapi = MagicMock()
    zapi.map.get.return_value = [{"sysmapid": "99"}]
    renderer = ZabbixSysmapRenderer(zapi=zapi)

    result = renderer.render(_plan("automap-existing"))

    assert result.target_id == "99"
    zapi.map.create.assert_not_called()
    zapi.map.update.assert_called_once()


def test_capabilities_declares_zabbix_features() -> None:
    zapi = MagicMock()
    renderer = ZabbixSysmapRenderer(zapi=zapi)
    caps = renderer.capabilities()
    assert caps.supports_nested_maps is True
    assert caps.supports_macros_in_labels is True
    assert caps.max_elements_per_map == 500
