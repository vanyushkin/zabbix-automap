"""Tests for the item-prefetch layer (``zabbix_automap.prefetch``).

The prefetch layer sits between EnrichmentPipeline and TopologyEngine: each
``PrefetchSpec`` describes one batched ``fetch_items`` call whose results
land in ``EnrichedHost.extras[<key>]``. These tests exercise both the
end-to-end Pipeline integration (for WAN) and the standalone ``apply_spec``
entry point (for the per-spec selection / failure semantics).
"""

from __future__ import annotations

from collections.abc import Iterator

from tests.fixtures.monitoring import build_facts
from tests.unit._pipeline_helpers import build_app_config as _build_app_config
from zabbix_automap.config.app import OutputConfig
from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    HostItem,
    ItemRef,
    RenderedMap,
    RenderPlan,
    ResolvedField,
)
from zabbix_automap.pipeline import Pipeline
from zabbix_automap.prefetch import (
    DEFAULT_PREFETCH_SPECS,
    PrefetchSpec,
    apply_spec,
    apply_specs,
)
from zabbix_automap.renderers._testing import CapturingMapRenderer
from zabbix_automap.sources._testing import FakeMonitoringSource


def _spec_for(extras_key: str) -> PrefetchSpec:
    """Look up one of the default specs by its ``extras_key``."""
    for spec in DEFAULT_PREFETCH_SPECS:
        if spec.extras_key == extras_key:
            return spec
    raise KeyError(extras_key)


def test_pipeline_prefetches_wan_items_for_routers() -> None:
    """Routers get extras['wan_items'] populated end-to-end via Pipeline.run()."""
    captured: list[EnrichedHost] = []

    class _CapturingTreeRenderer(CapturingMapRenderer):
        def render(self, plan: RenderPlan) -> RenderedMap:
            for node in _walk_nodes(plan.layout.tree.root):
                host = node.metadata.host
                if host is not None:
                    captured.append(host)
            return super().render(plan)

    def _walk_nodes(node: HierarchyNode) -> Iterator[HierarchyNode]:
        yield node
        for child in node.children:
            yield from _walk_nodes(child)

    router_facts = build_facts(
        host_id="100",
        technical_name="rtr-msk-01",
        display_name="rtr-msk-01",
        inventory={
            "site_country": "EU",
            "site_city": "Moscow",
            "site_rack": "router",
            "clients": "demo",
            "networks": "10.0.0.0/24",
        },
        groups=["Templates/OS"],
        items=[
            HostItem(item_id="i1", key="net.if.in[eth0]", units="bps"),
            HostItem(item_id="i2", key="net.if.out[eth0]", units="bps"),
        ],
    )

    fake = FakeMonitoringSource(hosts=[router_facts])
    config = _build_app_config(output=OutputConfig(unscoped_map=True))
    Pipeline(config, source=fake, renderer=_CapturingTreeRenderer()).run()

    routers = [h for h in captured if h.role and h.role.value == "router"]
    assert routers, "router host not captured"
    rf = routers[0].extras.get("wan_items")
    assert rf is not None
    refs = rf.value
    assert isinstance(refs, tuple)
    assert len(refs) == 2
    in_ref, out_ref = refs
    assert isinstance(in_ref, ItemRef) and in_ref.key == "net.if.in[eth0]"
    assert isinstance(out_ref, ItemRef) and out_ref.key == "net.if.out[eth0]"


def test_apply_spec_host_traffic_populates_extras_for_vms() -> None:
    """``host_traffic_items`` spec stamps eth0 in/out refs on vm/server/hypervisor."""
    raw = build_facts(
        host_id="1",
        technical_name="vm-x",
        macros={"{$AUTOMAP_HOST_IF}": "eth0"},
        items=[
            HostItem(item_id="11", key="net.if.in[eth0]", units="bps"),
            HostItem(item_id="12", key="net.if.out[eth0]", units="bps"),
        ],
    )
    vm = EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value="vm", source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        networks=ResolvedField(value=[], source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
    )
    src = FakeMonitoringSource(hosts=[raw])

    out = apply_spec([vm], src, _spec_for("host_traffic_items"))

    assert "host_traffic_items" in out[0].extras
    pair = out[0].extras["host_traffic_items"].value
    assert isinstance(pair, tuple)
    in_ref, out_ref = pair
    assert in_ref.item_id == "11"
    assert in_ref.key == "net.if.in[eth0]"
    assert out_ref.item_id == "12"
    assert out_ref.key == "net.if.out[eth0]"


def test_apply_spec_host_traffic_skips_routers() -> None:
    """Routers already get refs via the WAN/router-LAN specs — must not double-stamp."""
    raw = build_facts(host_id="1", technical_name="r-x")
    router = EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value="router", source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        networks=ResolvedField(value=[], source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
    )
    src = FakeMonitoringSource(hosts=[raw])

    out = apply_spec([router], src, _spec_for("host_traffic_items"))

    assert "host_traffic_items" not in out[0].extras


def test_apply_spec_vpn_traffic_populates_extras_for_vpn_servers() -> None:
    """The ``vpn_traffic_items`` spec stamps tun0 refs on hosts tagged
    ``automap.vpn_localnet``."""
    raw = build_facts(
        host_id="1",
        technical_name="server-fra-00",
        macros={"{$AUTOMAP_VPN_IF}": "tun0"},
        tags={"automap.vpn_localnet": ["10.0.0.0/24"]},
        items=[
            HostItem(item_id="21", key="net.if.in[tun0]", units="bps"),
            HostItem(item_id="22", key="net.if.out[tun0]", units="bps"),
        ],
    )
    server = EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value="server", source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        networks=ResolvedField(value=[], source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
    )
    src = FakeMonitoringSource(hosts=[raw])

    out = apply_spec([server], src, _spec_for("vpn_traffic_items"))

    assert "vpn_traffic_items" in out[0].extras
    pair = out[0].extras["vpn_traffic_items"].value
    assert isinstance(pair, tuple)
    in_ref, out_ref = pair
    assert in_ref.item_id == "21"
    assert in_ref.key == "net.if.in[tun0]"
    assert out_ref.item_id == "22"


def test_apply_spec_vpn_traffic_skips_non_vpn_hosts() -> None:
    """A vm without automap.vpn_localnet must not get vpn_traffic_items."""
    raw = build_facts(host_id="2", technical_name="vm-x")
    vm = EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value="vm", source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        networks=ResolvedField(value=[], source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
    )
    src = FakeMonitoringSource(hosts=[raw])

    out = apply_spec([vm], src, _spec_for("vpn_traffic_items"))

    assert "vpn_traffic_items" not in out[0].extras


def test_default_specs_cover_expected_extras_keys() -> None:
    """The default spec tuple is the contract every downstream rule reads from."""
    keys = {s.extras_key for s in DEFAULT_PREFETCH_SPECS}
    assert keys == {"wan_items", "router_lan_items", "host_traffic_items", "vpn_traffic_items"}


def test_apply_specs_threads_enriched_through_each_spec() -> None:
    """``apply_specs`` runs each spec in order; an empty selector list
    leaves enriched unchanged."""
    raw = build_facts(host_id="9", technical_name="standalone")
    host = EnrichedHost(
        raw=raw,
        location=None,
        city=None,
        role=ResolvedField(value="server", source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="t", confidence=1.0),
        networks=ResolvedField(value=[], source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
    )
    src = FakeMonitoringSource(hosts=[raw])

    out = apply_specs([host], src, specs=())
    assert out == [host]
