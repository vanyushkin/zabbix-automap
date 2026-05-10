"""K2: heuristic canvas-size check unit tests.

Tests for :mod:`zabbix_automap.config.canvas_check`.
"""

from __future__ import annotations

import pytest

from zabbix_automap.config.app import AppConfig, RendererConfig, SourceConfig
from zabbix_automap.config.canvas_check import (
    check_canvas_sizes,
    estimate_min_canvas,
    iter_canvases,
)
from zabbix_automap.config.output import (
    CanvasConfig,
    LayoutSearchConfig,
    OutputConfig,
    PerScopeLayoutSearch,
    VariantConfig,
)
from zabbix_automap.config.topology_spec import CitySpec, ClientSpec, TopologySpec
from zabbix_automap.contracts.primitives import (
    HypervisorClusterPrimitive,
    RouterPrimitive,
    ServerGroupPrimitive,
)

# ── Helpers ──────────────────────────────────────────────────────────────────


def _spec(*city_specs_per_client: list[CitySpec]) -> TopologySpec:
    """Build a TopologySpec from per-client city lists."""
    clients = [
        ClientSpec(name=f"client-{i}", cities=cities)
        for i, cities in enumerate(city_specs_per_client)
    ]
    return TopologySpec(clients=clients)


def _city(city_name: str, *blocks: object) -> CitySpec:
    return CitySpec(
        location="L",
        city=city_name,
        blocks=list(blocks),  # type: ignore[arg-type]
    )


def _router(peer_cities: list[str] | None = None) -> RouterPrimitive:
    return RouterPrimitive(type="router", index=0, peer_cities=peer_cities or [])


def _hyper(subnet_count: int = 1, vms_per_subnet: int = 3) -> HypervisorClusterPrimitive:
    return HypervisorClusterPrimitive(
        type="hypervisor_cluster",
        subnet_count=subnet_count,
        vms_per_subnet=vms_per_subnet,
    )


def _servers(count: int = 2) -> ServerGroupPrimitive:
    return ServerGroupPrimitive(type="server_group", count=count)


def _make_app_config(
    spec: TopologySpec | None,
    default_canvas: CanvasConfig | None = None,
    per_scope: dict[str, PerScopeLayoutSearch] | None = None,
) -> AppConfig:
    """Build a minimal AppConfig for check_canvas_sizes testing."""
    source = SourceConfig(
        type="zabbix",
        zabbix={"url": "http://localhost", "api_token": "tok"},  # type: ignore[arg-type]
    )
    renderer = RendererConfig()
    ls = LayoutSearchConfig()
    if default_canvas is not None:
        ls = LayoutSearchConfig(canvas=default_canvas)
    output = OutputConfig(layout_search=ls, per_scope_layout_search=per_scope or {})

    return AppConfig(
        source=source,
        renderer=renderer,
        topology_spec=spec,
        output=output,
    )


# ── estimate_min_canvas ───────────────────────────────────────────────────────


def test_estimate_none_returns_floor() -> None:
    assert estimate_min_canvas(None) == (800, 600)


def test_estimate_empty_clients_returns_floor() -> None:
    assert estimate_min_canvas(TopologySpec(clients=[])) == (800, 600)


def test_estimate_grows_with_city_count() -> None:
    one_city = _spec([_city("A", _router())])
    four_cities = _spec([_city(f"C{i}", _router()) for i in range(4)])
    w1, _ = estimate_min_canvas(one_city)
    w4, _ = estimate_min_canvas(four_cities)
    assert w4 > w1, "4 cities must produce a wider minimum than 1 city"


def test_estimate_grows_with_subnet_blocks() -> None:
    """Adding hypervisor subnet blocks must raise the minimum height estimate."""
    one_city_no_subnet = _spec([_city("A", _router())])
    one_city_with_subnet = _spec([_city("A", _router(), _hyper(subnet_count=3))])
    _, h_plain = estimate_min_canvas(one_city_no_subnet)
    _, h_subnet = estimate_min_canvas(one_city_with_subnet)
    assert h_subnet > h_plain, "subnet blocks should increase the height estimate"


def test_estimate_includes_shared_cities() -> None:
    """Cities in spec.shared must count toward the estimate.

    Uses 1 client city vs 1 client city + 3 shared cities (=4 total) so that
    the column count changes from 1 to 2, producing a wider minimum.
    """
    spec_one_city = _spec([_city("A", _router())])
    spec_four_cities = TopologySpec(
        clients=[ClientSpec(name="c", cities=[_city("A", _router())])],
        shared=[_city("B", _router()), _city("C", _router()), _city("D", _router())],
    )
    w1, _ = estimate_min_canvas(spec_one_city)
    w4, _ = estimate_min_canvas(spec_four_cities)
    assert w4 > w1, "4 total cities (1 client + 3 shared) must estimate wider than 1 city"


# ── iter_canvases ──────────────────────────────────────────────────────────────


def test_iter_canvases_default_only() -> None:
    """No per_scope overrides → only the default canvas is yielded."""
    cfg = _make_app_config(None)
    canvases = list(iter_canvases(cfg))
    assert len(canvases) == 1
    label = canvases[0][1]
    assert label == "default"


def test_iter_canvases_per_scope_inline() -> None:
    """An inline per-scope canvas override is yielded as the scope name."""
    per_scope = {"admin": PerScopeLayoutSearch(canvas=CanvasConfig(width=2560, height=1440))}
    cfg = _make_app_config(None, per_scope=per_scope)
    canvases = list(iter_canvases(cfg))
    labels = {label for _, label in canvases}
    assert "default" in labels
    assert "admin" in labels


def test_iter_canvases_variants() -> None:
    """Multi-variant scopes produce one entry per variant."""
    per_scope = {
        "unscoped": PerScopeLayoutSearch(
            variants=[
                VariantConfig(name="office", canvas=CanvasConfig(width=1920, height=1080)),
                VariantConfig(name="wall", canvas=CanvasConfig(width=7680, height=4320)),
            ]
        )
    }
    cfg = _make_app_config(None, per_scope=per_scope)
    canvases = list(iter_canvases(cfg))
    labels = {label for _, label in canvases}
    assert "unscoped/office" in labels
    assert "unscoped/wall" in labels


# ── check_canvas_sizes ────────────────────────────────────────────────────────


def test_check_no_spec_returns_empty() -> None:
    cfg = _make_app_config(None)
    assert check_canvas_sizes(cfg) == []


def test_check_large_canvas_no_warning() -> None:
    """A large canvas must not produce a spurious warning for a small topology."""
    spec = _spec([_city("A", _router()), _city("B", _router())])
    cfg = _make_app_config(spec, default_canvas=CanvasConfig(width=7680, height=4320))
    assert check_canvas_sizes(cfg) == []


def test_check_warns_when_canvas_too_small() -> None:
    """A tiny canvas with a multi-city topology must trigger a warning."""
    spec = _spec(
        [
            _city("Moscow", _router(), _hyper(subnet_count=1, vms_per_subnet=3)),
            _city("SPb", _router()),
            _city("Frankfurt", _router(), _hyper(subnet_count=1, vms_per_subnet=2)),
            _city("Paris", _router()),
        ]
    )
    # 640×480 is far too small for 4 cities + subnet blocks.
    cfg = _make_app_config(spec, default_canvas=CanvasConfig(width=640, height=480))
    warnings = check_canvas_sizes(cfg)
    assert len(warnings) >= 1
    assert "default" in warnings[0]
    assert "640x480" in warnings[0]


def test_check_aspect_aware_wide_canvas_no_warning() -> None:
    """A 3440×1440 ultrawide canvas for 6 small cities should not warn.

    Wide canvases can pack more columns, so the height constraint relaxes.
    """
    cities = [_city(f"C{i}", _router()) for i in range(6)]
    spec = _spec(cities)
    cfg = _make_app_config(spec, default_canvas=CanvasConfig(width=3440, height=1440))
    assert check_canvas_sizes(cfg) == []


def test_check_warns_for_standard_hd_with_many_cities() -> None:
    """A 1920×1080 canvas with 4 cities + subnet blocks must warn."""
    spec = _spec(
        [
            _city("Moscow", _router(), _hyper(subnet_count=1)),
            _city("SPb", _router()),
            _city("Frankfurt", _router(), _hyper(subnet_count=1)),
            _city("Paris", _router()),
        ]
    )
    cfg = _make_app_config(spec, default_canvas=CanvasConfig(width=1920, height=1080))
    warnings = check_canvas_sizes(cfg)
    assert len(warnings) >= 1, "should warn on 1920x1080 for this topology"


@pytest.mark.parametrize(
    "width,height,expect_warning",
    [
        (7680, 4320, False),  # wall display — always fine
        (3440, 1440, False),  # ultrawide — fine for small topology
        (1920, 1080, True),  # standard HD with subnet-dense topology
        (640, 480, True),  # tiny canvas — definitely too small
    ],
)
def test_check_parameterized_canvas_sizes(width: int, height: int, expect_warning: bool) -> None:
    """Canvas-size effect on warnings for a fixed 4-city 2-subnet topology."""
    spec = _spec(
        [
            _city("Moscow", _router(), _hyper(subnet_count=1)),
            _city("SPb", _router()),
            _city("Frankfurt", _router(), _hyper(subnet_count=1)),
            _city("Paris", _router()),
        ]
    )
    cfg = _make_app_config(spec, default_canvas=CanvasConfig(width=width, height=height))
    warnings = check_canvas_sizes(cfg)
    if expect_warning:
        assert len(warnings) >= 1, f"expected warning for {width}x{height}"
    else:
        assert warnings == [], f"unexpected warning for {width}x{height}: {warnings}"
