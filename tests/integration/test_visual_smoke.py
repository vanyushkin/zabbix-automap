"""Visual smoke - hermetic geometry + structural assertions.

Runs against an in-memory Pipeline (FakeMonitoringSource + CapturingMapRenderer);
no Docker required. Heavier visual-regression coverage stays in
``tests/integration/test_visual.py`` and is gated by ``scripts/test visual``.

This file lives under ``tests/integration/`` for organisational consistency
with the heavier visual suite, but does NOT request the ``zabbix_stack``
fixture (now opt-in, no longer ``autouse=True``), so qa.sh can run it
without Docker.
"""

from __future__ import annotations

from zabbix_automap.config.app import AppConfig
from zabbix_automap.contracts import RawHostFacts
from zabbix_automap.pipeline import Pipeline
from zabbix_automap.renderers._testing import CapturingMapRenderer
from zabbix_automap.sources._testing import FakeMonitoringSource


def _host(
    host_id: str,
    name: str,
    *,
    inventory: dict[str, str] | None = None,
) -> RawHostFacts:
    return RawHostFacts(
        source="hyp",
        host_id=host_id,
        technical_name=name,
        display_name=name,
        inventory=inventory or {},
    )


def test_smoke_minimal_topology() -> None:
    """A 2-host map renders with both hosts at distinct, in-canvas positions."""
    cfg = AppConfig.model_validate(
        {
            "source": {"type": "zabbix", "zabbix": {"url": "http://fake/api"}},
            "renderer": {
                "type": "zabbix_sysmap",
                "automap_name_prefix": "automap-",
            },
            "output": {
                "per_client_maps": False,
                "admin_overview": False,
                "unscoped_map": True,
            },
            "topology": {
                "rules": [
                    {
                        "rule": "initial_placement",
                        "params": {"grouping_field_path": ["city"]},
                        "enabled": True,
                    }
                ]
            },
            "enrichment": {
                "resolvers": {
                    "city": {
                        "sources": [{"type": "default", "value": "Moscow"}],
                        "multi": False,
                    }
                }
            },
        }
    )
    source = FakeMonitoringSource(hosts=[_host("1", "h1"), _host("2", "h2")])
    renderer = CapturingMapRenderer()
    pipeline = Pipeline(cfg, source=source, renderer=renderer)
    report = pipeline.run()

    assert report.errors == []
    plan = renderer.captured_plans[-1]  # most recent plan
    assert "host:1" in plan.element_visuals
    assert "host:2" in plan.element_visuals

    # Topology: root -> "Moscow" (city container) -> host:1, host:2
    city_container = plan.layout.tree.root.children[0]
    h1_geom = city_container.children[0].geometry
    h2_geom = city_container.children[1].geometry
    assert h1_geom is not None and h2_geom is not None
    # Distinct positions, both inside canvas.
    assert (h1_geom.x, h1_geom.y) != (h2_geom.x, h2_geom.y)
    canvas = plan.layout.canvas
    for geom in (h1_geom, h2_geom):
        assert canvas.x <= geom.x
        assert geom.x + geom.width <= canvas.x + canvas.width
        assert canvas.y <= geom.y
        assert geom.y + geom.height <= canvas.y + canvas.height


def test_smoke_consolidated_internet_clouds() -> None:
    """A city with a router + an internet-facing host emits at most :wan + :edge."""
    cfg = AppConfig.model_validate(
        {
            "source": {"type": "zabbix", "zabbix": {"url": "http://fake/api"}},
            "renderer": {
                "type": "zabbix_sysmap",
                "automap_name_prefix": "automap-",
            },
            "output": {
                "per_client_maps": False,
                "admin_overview": False,
                "unscoped_map": True,
            },
            "topology": {
                "rules": [
                    {
                        "rule": "initial_placement",
                        "params": {
                            "grouping_field_path": ["city"],
                            "gateway_roles": ["router"],
                        },
                    },
                    {"rule": "internet.clouds"},
                ]
            },
            "enrichment": {
                "resolvers": {
                    "city": {
                        "sources": [{"type": "inventory_field", "field": "site_city"}],
                    },
                    "role": {
                        "sources": [{"type": "inventory_field", "field": "site_rack"}],
                    },
                }
            },
        }
    )
    hosts = [
        _host("1", "rtr-msk", inventory={"site_city": "Moscow", "site_rack": "router"}),
        _host(
            "2",
            "hyp-msk",
            inventory={"site_city": "Moscow", "site_rack": "hypervisor"},
        ),
    ]
    source = FakeMonitoringSource(hosts=hosts)
    renderer = CapturingMapRenderer()
    Pipeline(cfg, source=source, renderer=renderer).run()
    plan = renderer.captured_plans[-1]

    internet_ids = [
        nid for nid, vis in plan.element_visuals.items() if vis.label_text == "Internet"
    ]
    assert len(internet_ids) <= 2, internet_ids
    # A router-only or hypervisor-only city would have 1; with both, exactly 2:
    assert {":wan" in nid or ":edge" in nid for nid in internet_ids} == {True}
    # Regression fence: no per-host internet clouds.
    assert not any(nid.startswith("internet:host:") for nid in internet_ids)
