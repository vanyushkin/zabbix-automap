"""Visual smoke - single hermetic geometry assertion.

Runs against an in-memory Pipeline (FakeMonitoringSource + CapturingMapRenderer);
no Docker required. Heavier visual-regression coverage stays in
``tests/integration/test_visual.py`` and is gated by ``scripts/test-visual.sh``.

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


def _host(host_id: str, name: str) -> RawHostFacts:
    return RawHostFacts(
        source="hyp",
        host_id=host_id,
        technical_name=name,
        display_name=name,
    )


def test_smoke_minimal_topology() -> None:
    """A 2-host map renders with both hosts at distinct, in-canvas positions."""
    cfg = AppConfig.model_validate(
        {
            "source": {"type": "zabbix", "url": "http://fake/api"},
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
