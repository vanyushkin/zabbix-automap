"""F-4 experiment: re-run v1.8 iter 6 on rebaselined fixtures to verify or
reject the ``outer_lane_width_px has no effect on crossings`` hypothesis.

Background
----------
v1.8 iter 6 changed the ``outer_lane_width_px`` multiplier from 1.5x → 2.0x
the inner-lane width and reported zero crossing change across all four
fixtures. That sweep ran under the screenshot-overwrite bug (fixed in
``9ab3a10``), so the result was suspect. After F-0 rebaseline (Task 1),
this script re-runs the same parameter sweep on the new baselines using
the geometry-scorer (Docker-free) so the verdict comes from the same
crossings-counting code path the pipeline uses internally.

How it works
------------
For each visual fixture YAML the script:

1. Loads ``AppConfig`` from the fixture (same path the integration suite
   uses).
2. Generates hosts in-memory via ``_RecordingHostWriter`` from the
   fixture's ``topology_spec``, then turns them into ``RawHostFacts`` —
   bypasses the live Zabbix backend entirely.
3. Runs the full ``Pipeline`` end-to-end with a custom search strategy
   (``_F4OuterMultiplierStrategy``) that mirrors ``NoSearchStrategy``'s
   layout selection but overrides the ``outer_lane_width_px`` parameter
   on the ``AdaptiveLayoutAlgorithm`` it constructs.
4. Reads ``Pipeline.run().search_history`` for every successfully
   rendered map, builds a ``ScoringGeometry`` from each winner layout,
   and aggregates crossings + canvas_area across the maps a fixture
   produces — matching how ``run_sweep.py`` aggregates per-fixture totals
   across the dumped SVGs.

Two runs per fixture: one with multiplier 1.5 (current default), one with
2.0. Reports per-fixture crossing delta. If any |delta| >= 1, F-4 is
confirmed (effect exists). All zero deltas → F-4 rejected.

Usage
-----
``.venv/bin/python -m tests.integration.calibration.run_f4_experiment``
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from zabbix_automap.config.app import AppConfig
from zabbix_automap.contracts import (
    HostInterface,
    IterationCandidate,
    NodeType,
    RawHostFacts,
    RendererCapabilities,
    SearchBudget,
    SearchResult,
    TopologyTree,
)
from zabbix_automap.contracts.pareto import ObjectiveVector
from zabbix_automap.contracts.scoring import CanvasTarget
from zabbix_automap.generator.orchestrator import TopologyGenerator
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder
from zabbix_automap.layout.search.base import Scope
from zabbix_automap.pipeline import Pipeline
from zabbix_automap.renderers._testing import CapturingMapRenderer
from zabbix_automap.routing.astar import AStarRoutingStrategy
from zabbix_automap.routing.base import EdgeRouter
from zabbix_automap.routing.gap_fill import GapFillStrategy
from zabbix_automap.routing.lane_track import LaneTrackStrategy
from zabbix_automap.sources._testing import FakeMonitoringSource

_FIXTURES = (
    "visual_topology.yaml",
    "visual_topology_lane.yaml",
    "visual_topology_gap.yaml",
    "visual_topology_astar.yaml",
)
_FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures"


# --------------------------------------------------------------------------- #
# In-memory host generation (round-trip pattern)                              #
# --------------------------------------------------------------------------- #


@dataclass
class _RecordingHostWriter:
    """Mirrors ``tests/unit/test_round_trip.py::_RecordingHostWriter``.

    Captures every ``create_host`` call so the fixture's ``topology_spec``
    can be turned into ``RawHostFacts`` for ``FakeMonitoringSource`` —
    no Zabbix backend required.
    """

    _next_id: int = 0
    hosts: list[dict[str, Any]] = field(default_factory=list)

    def ensure_group(self, name: str) -> str:
        return f"group:{name}"

    def create_host(
        self,
        *,
        hostname: str,
        visible_name: str,
        group_ids: list[str],
        inventory: dict[str, str],
        macros: dict[str, str],
        tag_prefix: str,
        ip: str,
        template_ids: list[str],
        tags: dict[str, list[str]] | None = None,
    ) -> str:
        self._next_id += 1
        host_id = str(self._next_id)
        self.hosts.append(
            {
                "host_id": host_id,
                "hostname": hostname,
                "visible_name": visible_name,
                "group_ids": group_ids,
                "inventory": inventory,
                "macros": macros,
                "tag_prefix": tag_prefix,
                "ip": ip,
                "template_ids": template_ids,
                "tags": tags or {},
            }
        )
        return host_id


def _hosts_to_facts(records: list[dict[str, Any]]) -> list[RawHostFacts]:
    """Convert recorded ``create_host`` kwargs to ``RawHostFacts``."""
    facts: list[RawHostFacts] = []
    for record in records:
        ip: str = record["ip"]
        groups = [g.removeprefix("group:") for g in record["group_ids"]]
        facts.append(
            RawHostFacts(
                source="recorded",
                host_id=record["host_id"],
                technical_name=record["hostname"],
                display_name=record["visible_name"],
                interfaces=[HostInterface(name="agent", ip=ip, is_main=True)],
                inventory=dict(record["inventory"]),
                tags=dict(record["tags"]),
                macros=dict(record["macros"]),
                groups=groups,
                items=[],
            )
        )
    return facts


# --------------------------------------------------------------------------- #
# Custom search strategy: mirrors NoSearchStrategy but overrides outer width  #
# --------------------------------------------------------------------------- #


@dataclass
class _F4OuterMultiplierStrategy:
    """Like ``NoSearchStrategy`` but with an ``outer_lane_width_multiplier`` knob.

    The multiplier is applied as
    ``outer_lane_width_px = int(_effective_lane_width(caps) * multiplier)``
    so we can compare 1.5 (current default in the codebase) against 2.0
    (v1.8 iter 6 hypothesis) on identical inputs.

    Only the ``reserved`` (admin/unscoped) layout uses the outer-lane band;
    the ``dense`` (per-client) layout ignores the parameter entirely. We
    still pass it through for both code paths so the experiment captures
    any unexpected behavioural drift.
    """

    name: str = "f4-outer-multiplier"
    multiplier: float = 1.5
    astar_host_threshold: int = 80
    unscoped_routing: str = "lane_track"

    def search(
        self,
        tree: TopologyTree,
        *,
        scope: Scope,
        capabilities: RendererCapabilities,
        canvas: CanvasTarget,
        scorer: GeometryScorer,
        budget: SearchBudget,
    ) -> SearchResult:
        del budget  # single-shot; budget is irrelevant
        host_count = _count_leaves(tree)
        outer_px = int(_inner_lane_width(capabilities) * self.multiplier)
        layout, router_name, router = self._historical_choice(
            scope,
            host_count,
            canvas,
            outer_px,
        )
        result = layout.compute(tree, capabilities=capabilities)
        result = router.route(result)
        sg = ScoringGeometryBuilder(capabilities).build(result)
        score, metrics, _ = scorer.score(sg)
        candidate = IterationCandidate(
            layout=result,
            layout_params=(("strategy", self.name), ("outer_mult", str(self.multiplier))),
            routing_strategy=router_name,
            score=score,
            metrics=metrics,
            objectives=ObjectiveVector(0.0, 0.0, 0.0, 0.0),
        )
        return SearchResult(
            winner=candidate,
            history=(candidate,),
            stopped_reason="exhausted",
            pareto_front=(candidate,),
        )

    def _historical_choice(
        self,
        scope: Scope,
        host_count: int,
        canvas: CanvasTarget,
        outer_px: int,
    ) -> tuple[AdaptiveLayoutAlgorithm, str, EdgeRouter]:
        if scope == "client":
            layout = AdaptiveLayoutAlgorithm(
                lane_strategy="dense",
                canvas_strategy="fit_to_screen",
                map_width=canvas.width,
                map_height=canvas.height,
                outer_lane_width_px=outer_px,
            )
            return layout, "gap_fill", GapFillStrategy()
        layout = AdaptiveLayoutAlgorithm(
            lane_strategy="reserved",
            canvas_strategy="fit_to_content",
            map_width=canvas.width,
            map_height=canvas.height,
            outer_lane_width_px=outer_px,
        )
        if host_count > self.astar_host_threshold:
            return layout, "astar", AStarRoutingStrategy()
        if scope == "unscoped" and self.unscoped_routing == "gap_fill":
            return layout, "gap_fill", GapFillStrategy()
        return layout, "lane_track", LaneTrackStrategy()


def _inner_lane_width(caps: RendererCapabilities) -> int:
    """Mirror ``AdaptiveLayoutAlgorithm._effective_lane_width`` defaults.

    The host_size default is ``48`` and the outer width is normally
    ``int(_effective_lane_width(caps) * 1.5)``. We need the same base
    inner width (``host_size + label_below_icon_px + 16``) here so the
    multiplier produces exactly the same outer band the layout would
    otherwise compute on its own.
    """
    host_size = 48
    return host_size + caps.label_below_icon_px + 16


def _count_leaves(tree: TopologyTree) -> int:
    count = 0

    def _walk(n: Any) -> None:
        nonlocal count
        if n.node_type == NodeType.HOST:
            count += 1
        for c in n.children:
            _walk(c)

    _walk(tree.root)
    return count


# --------------------------------------------------------------------------- #
# Per-fixture run                                                             #
# --------------------------------------------------------------------------- #


def _load_fixture(fixture_name: str) -> AppConfig:
    """Load AppConfig from a visual fixture, neutralising the live-stack bits.

    The visual fixtures point at ``http://localhost:8081`` and configure a
    ``zabbix_sysmap`` renderer; we need neither here because we'll inject
    ``FakeMonitoringSource`` and ``CapturingMapRenderer`` directly into
    Pipeline. The url + auth fields are still validated by pydantic, so
    we leave them untouched.
    """
    cfg_path = _FIXTURE_DIR / fixture_name
    data: dict[str, Any] = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    return AppConfig.model_validate(data)


def _generate_hosts(cfg: AppConfig) -> list[RawHostFacts]:
    assert cfg.topology_spec is not None, "fixture has no topology_spec"
    writer = _RecordingHostWriter()
    TopologyGenerator(writer=writer, tag_prefix="f4-experiment").generate(cfg.topology_spec)
    return _hosts_to_facts(writer.hosts)


@dataclass(frozen=True)
class _PerFixtureResult:
    crossings: int
    canvas_area: int
    map_count: int


class _F4Pipeline(Pipeline):
    """Pipeline subclass that swaps the search strategy for the F-4 experiment.

    Overrides ``_search_for`` to return the ``_F4OuterMultiplierStrategy``
    while preserving the original scorer/canvas/budget so the rest of the
    pipeline (enrichment, topology, render policy, capturing renderer)
    runs exactly as production. Subclassing is preferred over monkey-
    patching the bound method because mypy strict rejects assigning to a
    method attribute, and a dedicated subclass keeps the override
    discoverable.
    """

    def __init__(
        self,
        config: AppConfig,
        *,
        outer_multiplier: float,
        source: FakeMonitoringSource,
        renderer: CapturingMapRenderer,
    ) -> None:
        super().__init__(config, source=source, renderer=renderer)
        self._outer_multiplier = outer_multiplier

    def _search_for(self, scope: str, search_cfg: Any) -> Any:
        _orig_strategy, scorer, canvas, budget = super()._search_for(scope, search_cfg)
        del _orig_strategy
        return (
            _F4OuterMultiplierStrategy(multiplier=self._outer_multiplier),
            scorer,
            canvas,
            budget,
        )


def _run_one(cfg: AppConfig, hosts: list[RawHostFacts], multiplier: float) -> _PerFixtureResult:
    """Run the pipeline once with the given outer-lane multiplier.

    Aggregates crossings + canvas_area across every map the pipeline
    rendered (per-client + admin + unscoped, depending on fixture
    output config). Uses a brand-new ``CapturingMapRenderer`` per call so
    no state leaks between runs.
    """
    source = FakeMonitoringSource(hosts=hosts)
    renderer = CapturingMapRenderer()
    pipeline = _F4Pipeline(cfg, outer_multiplier=multiplier, source=source, renderer=renderer)
    report = pipeline.run()
    if report.errors:
        # Errors are per-map; surface them so the experiment doesn't
        # silently lose a fixture's output.
        print(
            f"  ! pipeline errors during multiplier={multiplier}: {report.errors}",
            file=sys.stderr,
        )

    total_crossings = 0
    total_canvas = 0
    for _, search_result in report.search_history:
        candidate = search_result.winner
        sg = ScoringGeometryBuilder(renderer.capabilities()).build(candidate.layout)
        total_crossings += candidate.metrics.crossings
        total_canvas += sg.canvas_width * sg.canvas_height

    return _PerFixtureResult(
        crossings=total_crossings,
        canvas_area=total_canvas,
        map_count=len(report.search_history),
    )


# --------------------------------------------------------------------------- #
# Driver                                                                      #
# --------------------------------------------------------------------------- #


def _iter_fixtures() -> Iterator[tuple[str, AppConfig, list[RawHostFacts]]]:
    for name in _FIXTURES:
        cfg = _load_fixture(name)
        hosts = _generate_hosts(cfg)
        yield name, cfg, hosts


def main() -> int:
    print("F-4 experiment — outer_lane_width_px effect on crossings")
    print(f"Fixtures: {len(_FIXTURES)}; multipliers: 1.5 (current default), 2.0")
    print()

    rows: list[tuple[str, _PerFixtureResult, _PerFixtureResult]] = []
    for fixture, cfg, hosts in _iter_fixtures():
        print(f"  running {fixture} ({len(hosts)} hosts)…", file=sys.stderr)
        baseline = _run_one(cfg, hosts, multiplier=1.5)
        candidate = _run_one(cfg, hosts, multiplier=2.0)
        rows.append((fixture, baseline, candidate))

    # Tabular summary
    header = (
        f"{'fixture':<32} "
        f"{'cross@1.5':>10} "
        f"{'cross@2.0':>10} "
        f"{'delta':>7} "
        f"{'canvas@1.5':>14} "
        f"{'canvas@2.0':>14}"
    )
    print()
    print(header)
    print("-" * len(header))
    confirmed = False
    for fixture, baseline, candidate in rows:
        delta = candidate.crossings - baseline.crossings
        if abs(delta) >= 1:
            confirmed = True
        print(
            f"{fixture:<32} "
            f"{baseline.crossings:>10} "
            f"{candidate.crossings:>10} "
            f"{delta:>+7} "
            f"{baseline.canvas_area:>14} "
            f"{candidate.canvas_area:>14}"
        )
    print()
    if confirmed:
        print("VERDICT: F-4 confirmed — outer_lane_width_px DOES affect crossings.")
    else:
        print("VERDICT: F-4 rejected — no fixture changed crossings; v1.8 conclusion holds.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
