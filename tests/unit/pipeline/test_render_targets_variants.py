"""Pipeline._render_targets() yields per-variant entries for multi-variant scopes."""

from __future__ import annotations

from zabbix_automap.config.app import AppConfig
from zabbix_automap.pipeline import Pipeline
from zabbix_automap.renderers._testing import CapturingMapRenderer
from zabbix_automap.sources._testing import FakeMonitoringSource


def _config_with_multi_variant_unscoped() -> AppConfig:
    return AppConfig.model_validate(
        {
            "source": {"type": "zabbix", "zabbix": {"url": "http://fake/api"}},
            "renderer": {
                "type": "zabbix_sysmap",
                "automap_name_prefix": "auto-",
                "automap_description_marker": "AUTOMAP",
            },
            "enrichment": {
                "resolvers": {
                    "clients": {
                        "sources": [{"type": "default", "value": "x"}],
                        "multi": True,
                    }
                }
            },
            "topology": {"rules": []},
            "render_policy": {},
            "output": {
                "per_client_maps": False,
                "admin_overview": False,
                "unscoped_map": True,
                "per_scope_layout_search": {
                    "unscoped": {
                        "variants": [
                            {"name": "office", "canvas": {"width": 1920, "height": 1080}},
                            {"name": "wall", "canvas": {"width": 7680, "height": 4320}},
                        ],
                    },
                },
            },
        }
    )


def test_render_targets_yields_one_per_variant() -> None:
    cfg = _config_with_multi_variant_unscoped()
    pipeline = Pipeline(
        cfg,
        source=FakeMonitoringSource(hosts=[]),
        renderer=CapturingMapRenderer(),
    )
    targets = list(pipeline._render_targets([]))
    names = [t[2] for t in targets]
    assert "auto-global-office" in names
    assert "auto-global-wall" in names
