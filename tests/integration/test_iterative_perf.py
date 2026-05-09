"""Pipeline run on iterative-scale fixture stays under wall-clock budget.

Sanity guard: the smart layout-search strategy on a moderate fixture (6
cities, ~30 hosts mirroring ``visual_topology_iterative.yaml``) must
complete in under 5 seconds. The budget is generous and exists to catch
accidental quadratic operations in the search loop, scoring, or
geometry — it is NOT a hard performance SLA.

The test is hermetic: ``FakeMonitoringSource`` + ``CapturingMapRenderer``
mean no Docker stack is required, so this guard runs in the standard
unit + integration pytest path on CI.
"""

from __future__ import annotations

import time

from tests.unit._pipeline_helpers import build_app_config, server
from zabbix_automap.config.app import OutputConfig
from zabbix_automap.config.output import (
    CanvasConfig,
    LayoutSearchConfig,
)
from zabbix_automap.contracts import RawHostFacts
from zabbix_automap.pipeline import Pipeline
from zabbix_automap.renderers._testing import CapturingMapRenderer
from zabbix_automap.sources._testing import FakeMonitoringSource

_PERF_BUDGET_SECONDS = 5.0

# Six cities, mirroring the iterative visual fixture's geographical
# spread. Five hosts per city brings the post-enrichment count to 30 —
# moderate, well under the A* host threshold, so smart-strategy SA-lite
# stays the dominant cost.
_CITIES = ("Moscow", "SPb", "Kazan", "Novosibirsk", "Yekaterinburg", "Vladivostok")
_HOSTS_PER_CITY = 5


def _build_iterative_hosts() -> list[RawHostFacts]:
    """Generate ~30 hosts across 6 cities, all on the same client.

    Single-client topology mirrors the iterative fixture (one ACME tenant
    spanning all six cities) and ensures the unscoped map is the
    interesting render. Host ids are stable so the test is deterministic.
    """
    hosts: list[RawHostFacts] = []
    host_id = 0
    for city in _CITIES:
        for _ in range(_HOSTS_PER_CITY):
            host_id += 1
            hosts.append(server(str(host_id), city=city, clients="acme"))
    return hosts


def _make_iterative_smart_pipeline() -> Pipeline:
    """Construct a pipeline configured for smart-strategy iterative search.

    ``max_iterations=16`` and ``plateau_iterations=3`` match the iterative
    fixture's intent: bounded search, generous enough to exercise the SA-lite
    loop end-to-end without pathologically running uncapped.
    """
    layout_search = LayoutSearchConfig(
        strategy="smart",
        max_iterations=16,
        plateau_iterations=3,
        canvas=CanvasConfig(width=1920, height=1080),
    )
    output = OutputConfig(
        per_client_maps=False,
        admin_overview=False,
        unscoped_map=True,
        layout_search=layout_search,
    )
    cfg = build_app_config(output=output)
    source = FakeMonitoringSource(hosts=_build_iterative_hosts())
    renderer = CapturingMapRenderer()
    return Pipeline(cfg, source=source, renderer=renderer)


def test_iterative_pipeline_perf_budget(capsys: object) -> None:
    """Iterative smart pipeline finishes in under 5 seconds.

    Generous budget; failure indicates a likely quadratic regression.
    Elapsed time is printed so the dev loop can spot creeping slowdowns
    well before they cross the threshold.
    """
    del capsys  # informational print captured by pytest -s
    pipeline = _make_iterative_smart_pipeline()
    start = time.monotonic()
    report = pipeline.run()
    elapsed = time.monotonic() - start
    print(f"iterative smart pipeline elapsed: {elapsed:.3f}s (budget {_PERF_BUDGET_SECONDS}s)")
    assert not report.errors, f"pipeline reported errors: {report.errors}"
    assert elapsed < _PERF_BUDGET_SECONDS, (
        f"iterative pipeline took {elapsed:.2f}s (budget {_PERF_BUDGET_SECONDS}s)"
    )
