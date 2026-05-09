"""Docker-free calibration sweep for the iterative-search before/after.

Runs the same 4 visual fixtures as :mod:`run_sweep` but drives the
pipeline through ``FakeMonitoringSource`` + ``CapturingMapRenderer`` so
no Zabbix backend is required. Reports per-fixture crossings and
canvas_area aggregated across every map a fixture produces, plus the
:func:`measure_score.score` value comparing against the rebaselined
``baseline.json``.

Used for Task 27 (final calibration sweep) when the live tests stack is
unavailable. Pattern mirrors ``run_f4_experiment.py``: load the YAML,
generate hosts in-memory via ``TopologyGenerator`` + a
``_RecordingHostWriter``, override ``output.layout_search.strategy``,
and read crossings from each map's ``SearchResult.winner``.

Usage
-----
``.venv/bin/python -m tests.integration.calibration.run_sweep_inmem \\
    --baseline tests/integration/calibration/baseline.json \\
    --strategy staged --label staged``
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml

from tests.integration.calibration.measure_score import Metrics, score
from zabbix_automap.config.app import AppConfig
from zabbix_automap.contracts import (
    HostInterface,
    RawHostFacts,
)
from zabbix_automap.generator.orchestrator import TopologyGenerator
from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder
from zabbix_automap.pipeline import Pipeline
from zabbix_automap.renderers._testing import CapturingMapRenderer
from zabbix_automap.sources._testing import FakeMonitoringSource

_FIXTURES = (
    "visual_topology.yaml",
    "visual_topology_lane.yaml",
    "visual_topology_gap.yaml",
    "visual_topology_astar.yaml",
)
_FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures"

Strategy = Literal["staged", "smart", "off"]


# --------------------------------------------------------------------------- #
# In-memory host generation (round-trip pattern)                              #
# --------------------------------------------------------------------------- #


@dataclass
class _RecordingHostWriter:
    """Captures every ``create_host`` call so a fixture's ``topology_spec``
    can be turned into ``RawHostFacts`` for ``FakeMonitoringSource``."""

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
# Per-fixture run                                                             #
# --------------------------------------------------------------------------- #


def _load_fixture(fixture_name: str, strategy: Strategy) -> AppConfig:
    """Load AppConfig and override layout_search.strategy uniformly."""
    cfg_path = _FIXTURE_DIR / fixture_name
    data: dict[str, Any] = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    output_block = data.setdefault("output", {})
    layout_search = output_block.setdefault("layout_search", {})
    layout_search["strategy"] = strategy
    return AppConfig.model_validate(data)


def _generate_hosts(cfg: AppConfig) -> list[RawHostFacts]:
    assert cfg.topology_spec is not None, "fixture has no topology_spec"
    writer = _RecordingHostWriter()
    TopologyGenerator(writer=writer, tag_prefix="sweep-inmem").generate(cfg.topology_spec)
    return _hosts_to_facts(writer.hosts)


@dataclass(frozen=True)
class _FixtureResult:
    crossings: int
    canvas_area: int
    map_count: int
    edge_overlap_px: int


def _run_one(cfg: AppConfig, hosts: list[RawHostFacts]) -> _FixtureResult:
    """Run the pipeline and aggregate crossings + canvas across all maps."""
    source = FakeMonitoringSource(hosts=hosts)
    renderer = CapturingMapRenderer()
    pipeline = Pipeline(cfg, source=source, renderer=renderer)
    report = pipeline.run()
    if report.errors:
        print(f"  ! pipeline errors: {report.errors}", file=sys.stderr)

    total_crossings = 0
    total_canvas = 0
    total_edge_overlap = 0
    caps = renderer.capabilities()
    for _map_name, search_result in report.search_history:
        candidate = search_result.winner
        sg = ScoringGeometryBuilder(caps).build(candidate.layout)
        total_crossings += candidate.metrics.crossings
        total_canvas += sg.canvas_width * sg.canvas_height
        total_edge_overlap += candidate.metrics.edge_overlap_px

    return _FixtureResult(
        crossings=total_crossings,
        canvas_area=total_canvas,
        map_count=len(report.search_history),
        edge_overlap_px=total_edge_overlap,
    )


def _load_baseline(path: Path) -> dict[str, dict[str, int]]:
    if not path.exists():
        return {}
    raw: dict[str, dict[str, int]] = json.loads(path.read_text(encoding="utf-8"))
    return raw


def main() -> int:
    parser = argparse.ArgumentParser(description="Docker-free iterative-search calibration sweep.")
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument(
        "--strategy",
        choices=("staged", "smart", "off"),
        required=True,
        help="Override output.layout_search.strategy on every fixture.",
    )
    parser.add_argument(
        "--label",
        default="default",
        help="Label printed in the CSV output rows (purely informational).",
    )
    parser.add_argument(
        "--save",
        type=Path,
        default=None,
        help=(
            "Write the per-fixture metrics dict to this JSON path "
            "(use to capture the 'off' strategy as a parity reference)."
        ),
    )
    args = parser.parse_args()

    baselines = _load_baseline(args.baseline)
    if not baselines:
        print(
            "ERROR: baseline.json missing or empty; rerun Task 1 first.",
            file=sys.stderr,
        )
        return 2

    captured: dict[str, dict[str, int]] = {}
    print("label,fixture,canvas,overlap,crossings,edge_overlap_px,score")
    scores: list[float] = []
    for fx in _FIXTURES:
        cfg = _load_fixture(fx, args.strategy)
        hosts = _generate_hosts(cfg)
        result = _run_one(cfg, hosts)
        # overlap_pixel_area is uniformly 0 in the SVG-baseline data set
        # because Zabbix bakes labels into the icon PNGs — keep it 0 so the
        # score function compares apples-to-apples against baseline.json.
        m = Metrics(
            canvas_area=result.canvas_area,
            overlap_pixel_area=0,
            crossing_count=result.crossings,
            edge_overlap_px=result.edge_overlap_px,
        )
        captured[fx] = {
            "canvas_area": m.canvas_area,
            "overlap_pixel_area": m.overlap_pixel_area,
            "crossing_count": m.crossing_count,
            "edge_overlap_px": m.edge_overlap_px,
        }
        base_dict = baselines.get(
            fx,
            {"canvas_area": 0, "overlap_pixel_area": 0, "crossing_count": 0},
        )
        # Tolerate baselines saved before F-16 (no edge_overlap_px field).
        base = Metrics(
            canvas_area=base_dict.get("canvas_area", 0),
            overlap_pixel_area=base_dict.get("overlap_pixel_area", 0),
            crossing_count=base_dict.get("crossing_count", 0),
            edge_overlap_px=base_dict.get("edge_overlap_px", 0),
        )
        s = score(m, baseline=base)
        scores.append(s)
        print(
            f"{args.label},{fx},{m.canvas_area},{m.overlap_pixel_area},"
            f"{m.crossing_count},{m.edge_overlap_px},{s:.1f}"
        )

    if scores:
        print(f"{args.label},MEAN,-,-,-,{statistics.mean(scores):.1f}")
        print(f"{args.label},WORST,-,-,-,{max(scores):.1f}")

    if args.save is not None:
        args.save.write_text(json.dumps(captured, indent=2, sort_keys=True), encoding="utf-8")
        print(f"# wrote {len(captured)} fixtures to {args.save}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
