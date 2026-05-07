# tests/unit/renderer/test_zabbix_sysmap.py
from typing import Any
from unittest.mock import MagicMock

from tests.conftest import make_host
from zabbix_automap.builder.graph import build_tree
from zabbix_automap.config.schema import (
    ConnectivityConfig,
    GroupingConfig,
    GroupingLevel,
    LayoutConfig,
    MapConfig,
)
from zabbix_automap.layout.adaptive import AdaptiveResult
from zabbix_automap.layout.engine import compute_layout
from zabbix_automap.models import HierarchyTree
from zabbix_automap.renderer.zabbix_sysmap import ZabbixSysmapRenderer, _icon_name


def _map_cfg(**kw: Any) -> MapConfig:
    return MapConfig(**kw)


def _layout_cfg() -> LayoutConfig:
    return LayoutConfig(padding=20, host_size=48)


def _grouping() -> GroupingConfig:
    return GroupingConfig(
        strategy="inventory",
        levels=[GroupingLevel(inventory_field="location")],
        fallback_label="Unknown",
    )


def _conn() -> ConnectivityConfig:
    return ConnectivityConfig(internet_node=False)


def _make_result(
    host_size: int = 48,
    map_w: int = 1920,
    map_h: int = 1080,
) -> AdaptiveResult:
    return AdaptiveResult(
        host_size=host_size,
        scale=1.0,
        map_width=map_w,
        map_height=map_h,
        overflow=False,
    )


def _make_renderer(mock_zapi: MagicMock, dry_run: bool = False) -> ZabbixSysmapRenderer:
    return ZabbixSysmapRenderer(
        zapi=mock_zapi,
        map_cfg=_map_cfg(),
        layout_cfg=_layout_cfg(),
        dry_run=dry_run,
    )


def _make_tree(host_count: int = 2) -> HierarchyTree:
    hosts = [
        make_host(str(i), f"host-{i:02d}", inventory={"location": "Russia"})
        for i in range(host_count)
    ]
    tree = build_tree(hosts, _grouping(), _conn())
    compute_layout(tree, _layout_cfg())
    return tree


def test_global_map_create_called() -> None:
    mock_zapi = MagicMock()
    mock_zapi.map.get.return_value = []
    mock_zapi.map.create.return_value = {"sysmapids": ["1"]}

    renderer = _make_renderer(mock_zapi)
    tree = _make_tree()
    renderer.render_global(tree, _make_result())

    mock_zapi.map.create.assert_called_once()
    payload = mock_zapi.map.create.call_args[0][0]
    assert payload["name"] == "Network Global"
    assert payload["width"] == 1920


def test_dry_run_skips_api_calls() -> None:
    mock_zapi = MagicMock()
    renderer = _make_renderer(mock_zapi, dry_run=True)
    tree = _make_tree()
    renderer.render_global(tree, _make_result())

    mock_zapi.map.create.assert_not_called()
    mock_zapi.map.update.assert_not_called()


def test_existing_map_updated_not_duplicated() -> None:
    mock_zapi = MagicMock()
    mock_zapi.map.get.return_value = [{"sysmapid": "42"}]
    mock_zapi.map.update.return_value = {}

    renderer = _make_renderer(mock_zapi)
    tree = _make_tree()
    renderer.render_global(tree, _make_result())

    mock_zapi.map.create.assert_not_called()
    mock_zapi.map.update.assert_called_once()
    payload = mock_zapi.map.update.call_args[0][0]
    assert payload["sysmapid"] == "42"


def test_icon_name_host_48() -> None:
    assert _icon_name("host", 48) == "Server_(48)"


def test_icon_name_gateway_96() -> None:
    assert _icon_name("gateway", 96) == "Router_(96)"


def test_icon_name_internet_24() -> None:
    assert _icon_name("internet", 24) == "Cloud_(24)"


def test_icon_name_host_128() -> None:
    assert _icon_name("host", 128) == "Server_(128)"


def test_host_elements_included_in_payload() -> None:
    mock_zapi = MagicMock()
    mock_zapi.map.get.return_value = []
    mock_zapi.map.create.return_value = {"sysmapids": ["1"]}

    renderer = _make_renderer(mock_zapi)
    tree = _make_tree(host_count=2)
    renderer.render_global(tree, _make_result())

    payload = mock_zapi.map.create.call_args[0][0]
    host_elems = [e for e in payload["selements"] if e["elementtype"] == 0]
    assert len(host_elems) == 2


def test_global_map_canvas_uses_result_dims() -> None:
    """render_global uses result.map_width/height, not map_cfg.width/height."""
    mock_zapi = MagicMock()
    mock_zapi.map.get.return_value = []
    mock_zapi.map.create.return_value = {"sysmapids": ["1"]}

    renderer = _make_renderer(mock_zapi)
    tree = _make_tree()
    renderer.render_global(tree, _make_result(map_w=3840, map_h=2160))

    payload = mock_zapi.map.create.call_args[0][0]
    assert payload["width"] == 3840
    assert payload["height"] == 2160


def test_hierarchical_auto_size_uses_node_dims() -> None:
    """When auto_size=True, each sub-map canvas equals node.width/height, not map_cfg dims."""
    mock_zapi = MagicMock()
    mock_zapi.map.get.return_value = []
    mock_zapi.map.create.return_value = {"sysmapids": ["1"]}

    renderer = ZabbixSysmapRenderer(
        zapi=mock_zapi,
        map_cfg=_map_cfg(auto_size=True),
        layout_cfg=_layout_cfg(),
    )
    tree = _make_tree(host_count=3)
    renderer.render_hierarchical(tree, _make_result())

    payload = mock_zapi.map.create.call_args[0][0]
    assert payload["width"] == tree.root.width
    assert payload["height"] == tree.root.height


def test_hierarchical_fixed_canvas_uses_map_cfg_dims() -> None:
    """When auto_size=False (default), sub-map canvas uses map_cfg.width/height."""
    mock_zapi = MagicMock()
    mock_zapi.map.get.return_value = []
    mock_zapi.map.create.return_value = {"sysmapids": ["1"]}

    renderer = ZabbixSysmapRenderer(
        zapi=mock_zapi,
        map_cfg=_map_cfg(width=800, height=600),
        layout_cfg=_layout_cfg(),
    )
    tree = _make_tree(host_count=3)
    renderer.render_hierarchical(tree, _make_result())

    payload = mock_zapi.map.create.call_args[0][0]
    assert payload["width"] == 800
    assert payload["height"] == 600


def test_localnet_element_included_in_global_map() -> None:
    """A localnet node is rendered as SELEM_IMAGE in the global map payload."""
    from zabbix_automap.models import HierarchyNode, HierarchyTree

    mock_zapi = MagicMock()
    mock_zapi.map.get.return_value = []
    mock_zapi.map.create.return_value = {"sysmapids": ["1"]}
    mock_zapi.image.get.return_value = [{"imageid": "99"}]

    root = HierarchyNode(
        id="root", label="Network", node_type="container", x=0, y=0, width=800, height=600
    )
    city = HierarchyNode(
        id="root/Russia", label="Russia", node_type="container", x=0, y=0, width=400, height=300
    )
    cloud = HierarchyNode(
        id="localnet:10.0.1.0/24@root/Russia",
        label="localnet\n10.0.1.0/24",
        node_type="localnet",
        x=100,
        y=100,
        width=48,
        height=48,
    )
    city.children.append(cloud)
    root.children.append(city)
    tree = HierarchyTree(root=root, links=[])

    renderer = _make_renderer(mock_zapi, dry_run=False)
    elements, _, _ = renderer._build_global_elements(tree, _make_result())
    localnet_elems = [e for e in elements if e.get("elementtype") == 4]
    assert len(localnet_elems) == 1
    assert localnet_elems[0]["label"] == "localnet\n10.0.1.0/24"
