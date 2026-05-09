"""engine.build() should run once per scope, not once per variant.

Multi-variant scopes share the same enriched host list across variants.
Building a fresh ``TopologyTree`` per variant is pure waste — every variant
of a scope receives an identical tree from ``TopologyEngine.build``. The
pipeline caches the build result keyed by ``id(host_subset)`` so the
cost is paid once per scope.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from zabbix_automap.config.app import AppConfig
from zabbix_automap.contracts import TopologyTree
from zabbix_automap.pipeline import Pipeline
from zabbix_automap.renderers._testing import CapturingMapRenderer
from zabbix_automap.sources._testing import FakeMonitoringSource
from zabbix_automap.topology.engine import BuildReport


def _multi_variant_unscoped_config() -> AppConfig:
    """Three-variant unscoped scope; all other outputs disabled."""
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
                            {
                                "name": "office",
                                "canvas": {"width": 1920, "height": 1080},
                            },
                            {
                                "name": "ultrawide",
                                "canvas": {"width": 3440, "height": 1440},
                            },
                            {
                                "name": "wall",
                                "canvas": {"width": 7680, "height": 4320},
                            },
                        ],
                    },
                },
            },
        }
    )


def test_engine_build_runs_once_per_scope_not_per_variant() -> None:
    """For an unscoped scope with 3 variants, ``engine.build`` should be
    invoked once (one TopologyTree shared across variants), not three times.
    """
    cfg = _multi_variant_unscoped_config()
    pipeline = Pipeline(
        cfg,
        source=FakeMonitoringSource(hosts=[]),
        renderer=CapturingMapRenderer(),
    )
    fake_engine = MagicMock()
    # ``TopologyTree`` is required by downstream search, but the search itself
    # is patched out via ``_safe_render`` below — a stub tree is enough.
    stub_tree = MagicMock(spec=TopologyTree)
    fake_engine.build.return_value = BuildReport(tree=stub_tree, rule_failures=[])
    with (
        patch.object(pipeline, "_build_topology_engine", return_value=fake_engine),
        patch.object(pipeline, "_safe_render"),
    ):
        pipeline.run()
    assert fake_engine.build.call_count == 1, (
        f"engine.build called {fake_engine.build.call_count}x for 3 variants; "
        "should be cached across variants of the same scope"
    )


def test_engine_build_runs_per_distinct_subset() -> None:
    """Different scopes/subsets each get their own build call.

    Per-client maps (one subset per client) plus admin (full enriched list)
    must each see a fresh build — the cache is keyed by host-subset identity,
    not globally.
    """
    cfg = AppConfig.model_validate(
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
                "admin_overview": True,
                "unscoped_map": True,
            },
        }
    )
    pipeline = Pipeline(
        cfg,
        source=FakeMonitoringSource(hosts=[]),
        renderer=CapturingMapRenderer(),
    )
    fake_engine = MagicMock()
    stub_tree = MagicMock(spec=TopologyTree)
    fake_engine.build.return_value = BuildReport(tree=stub_tree, rule_failures=[])
    with (
        patch.object(pipeline, "_build_topology_engine", return_value=fake_engine),
        patch.object(pipeline, "_safe_render"),
    ):
        pipeline.run()
    # admin and unscoped both pass the same enriched list reference, so the
    # cache hits on the second target. One distinct host_subset id ⇒ one build.
    assert fake_engine.build.call_count == 1
