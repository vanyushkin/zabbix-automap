"""Production wiring of per_fixture_evaluator using the in-memory pipeline.

For each (fixture YAML, candidate ScoreWeights) pair, this evaluator:
1. Loads the fixture's AppConfig.
2. Overrides config.output.layout_search.weights with the candidate weights.
3. Generates synthetic hosts via TopologyGenerator + _RecordingHostWriter.
4. Runs Pipeline through FakeMonitoringSource + CapturingMapRenderer.
5. Aggregates per-map SearchResult into a single FixtureRunSummary
   (sums winner_score across maps, takes per-axis (min, max) over all
   per-map fronts).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from zabbix_automap.calibration.contracts import FixtureRunSummary
from zabbix_automap.config.app import AppConfig
from zabbix_automap.contracts import IterationCandidate, ObjectiveVector, SearchResult
from zabbix_automap.contracts.facts import HostInterface, RawHostFacts
from zabbix_automap.contracts.scoring import Metrics, ScoreWeights
from zabbix_automap.generator.orchestrator import TopologyGenerator
from zabbix_automap.pipeline import Pipeline
from zabbix_automap.renderers._testing import CapturingMapRenderer
from zabbix_automap.sources._testing import FakeMonitoringSource


@dataclass
class _RecordingHostWriter:
    """Captures TopologyGenerator host writes for replay through FakeMonitoringSource."""

    _next_id: int = 0
    hosts: list[dict[str, Any]] = field(default_factory=list)

    def ensure_group(self, name: str) -> str:
        """Stub group creation; returns a deterministic group id."""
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
        """Capture a host record; returns a fresh deterministic id."""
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


def _load_config_with_weights(yaml_path: Path, weights: ScoreWeights) -> AppConfig:
    """Read a fixture YAML; override layout_search.weights with the candidate."""
    raw: dict[str, Any] = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    output = raw.setdefault("output", {})
    layout_search = output.setdefault("layout_search", {})
    layout_search["weights"] = {
        "crossings": weights.crossings,
        "host_label_overlap": weights.host_label_overlap,
        "link_label_overlap": weights.link_label_overlap,
        "aspect_penalty": weights.aspect_penalty,
        "canvas_growth": weights.canvas_growth,
        "canvas_growth_budget": weights.canvas_growth_budget,
        "canvas_hard_cap": weights.canvas_hard_cap,
        "edge_overlap": weights.edge_overlap,
        "edge_overlap_angle_tol_deg": weights.edge_overlap_angle_tol_deg,
        "edge_overlap_dist_tol_px": weights.edge_overlap_dist_tol_px,
        "container_label_overlap": weights.container_label_overlap,
        "container_border_cross": weights.container_border_cross,
        "cluster_aspect_penalty": weights.cluster_aspect_penalty,
        "icon_label_overlap": weights.icon_label_overlap,
        "parent_fill_penalty": weights.parent_fill_penalty,
        "child_overflow_penalty": weights.child_overflow_penalty,  # G2
        "host_outside_container_penalty": weights.host_outside_container_penalty,  # G2
        "scale_floor_penalty": weights.scale_floor_penalty,  # G5
    }
    return AppConfig.model_validate(raw)


_AXIS_NAME_BY_INDEX: tuple[str, ...] = (
    "link_clarity",
    "label_clarity",
    "container_respect",
    "canvas_fit",
)


# Fixed yardstick: judge every chosen layout with these weights, regardless of which
# weights the search loop used to *pick* it. Without this, the calibration objective
# is gameable — small candidate weights produce small candidate scores, which lowers
# the objective ratio against baseline regardless of actual layout quality.
_YARDSTICK_WEIGHTS: ScoreWeights = ScoreWeights()


def _yardstick_score_and_objectives(
    metrics: Metrics,
) -> tuple[float, ObjectiveVector]:
    """Recompute (score, ObjectiveVector) from raw ``metrics`` using default ScoreWeights.

    Mirrors :meth:`GeometryScorer.score` arithmetic on already-extracted raw
    metrics. Used by the calibration evaluator to compare layouts on a fixed
    yardstick, independent of the candidate weights that drove the search.
    """
    weights = _YARDSTICK_WEIGHTS
    if (metrics.canvas_growth_ratio - 1.0) > weights.canvas_hard_cap:
        link_clarity = (
            weights.crossings * metrics.crossings + weights.edge_overlap * metrics.edge_overlap_px
        )
        label_clarity = (
            weights.host_label_overlap * metrics.host_label_overlap_px
            + weights.link_label_overlap * metrics.link_label_overlap_px
            + weights.container_label_overlap * metrics.container_label_overlap_px
            + weights.icon_label_overlap * metrics.icon_label_overlap_px
        )
        container_respect = (
            weights.container_border_cross * metrics.container_border_crossings
            + weights.child_overflow_penalty * metrics.child_overflow_parent_area
            + weights.host_outside_container_penalty * metrics.host_outside_container_count
        )
        return math.inf, ObjectiveVector(
            link_clarity=link_clarity,
            label_clarity=label_clarity,
            container_respect=container_respect,
            canvas_fit=math.inf,
        )
    growth_over_budget = max(0.0, metrics.canvas_growth_ratio - 1.0 - weights.canvas_growth_budget)
    link_clarity = (
        weights.crossings * metrics.crossings + weights.edge_overlap * metrics.edge_overlap_px
    )
    label_clarity = (
        weights.host_label_overlap * metrics.host_label_overlap_px
        + weights.link_label_overlap * metrics.link_label_overlap_px
        + weights.container_label_overlap * metrics.container_label_overlap_px
        + weights.icon_label_overlap * metrics.icon_label_overlap_px
    )
    container_respect = (
        weights.container_border_cross * metrics.container_border_crossings
        + weights.child_overflow_penalty * metrics.child_overflow_parent_area
        + weights.host_outside_container_penalty * metrics.host_outside_container_count
    )
    canvas_fit = (
        weights.aspect_penalty * metrics.aspect_deviation
        + weights.canvas_growth * growth_over_budget
        + weights.cluster_aspect_penalty * metrics.cluster_aspect_deviation_sum
        + weights.parent_fill_penalty * metrics.parent_fill_deviation_sum
        + weights.scale_floor_penalty * metrics.scale_below_floor  # G5
    )
    score = link_clarity + label_clarity + container_respect + canvas_fit
    return score, ObjectiveVector(
        link_clarity=link_clarity,
        label_clarity=label_clarity,
        container_respect=container_respect,
        canvas_fit=canvas_fit,
    )


def _aggregate_search_results(
    fixture_name: str,
    search_history: list[tuple[str, SearchResult]],
) -> FixtureRunSummary:
    """Sum yardstick-scored winner across maps; per-axis ranges from yardstick-rescored fronts.

    Each map's chosen winner is re-scored with the default ``ScoreWeights``
    yardstick. This makes the calibration objective measure layout quality
    independent of the candidate weights that drove the search choice.
    """
    if not search_history:
        return FixtureRunSummary(
            fixture=fixture_name,
            winner_score=0.0,
            winner_objectives=ObjectiveVector(0.0, 0.0, 0.0, 0.0),
            pareto_size=0,
            pareto_axis_ranges=((0.0, 0.0),) * 4,
            winner_aspect_deviation=0.0,
        )
    total_score = 0.0
    summed_objectives = [0.0, 0.0, 0.0, 0.0]
    pareto_size_sum = 0
    axis_lo = [float("inf")] * 4
    axis_hi = [float("-inf")] * 4
    aspect_devs: list[float] = []
    for _map_name, search_result in search_history:
        cand: IterationCandidate = search_result.winner
        winner_score, winner_obj = _yardstick_score_and_objectives(cand.metrics)
        total_score += winner_score
        for i, axis_name in enumerate(_AXIS_NAME_BY_INDEX):
            summed_objectives[i] += getattr(winner_obj, axis_name)
        pareto_size_sum += len(search_result.pareto_front)
        aspect_devs.append(cand.metrics.aspect_deviation)
        for member in search_result.pareto_front:
            _, member_obj = _yardstick_score_and_objectives(member.metrics)
            for i, axis_name in enumerate(_AXIS_NAME_BY_INDEX):
                v = getattr(member_obj, axis_name)
                axis_lo[i] = min(axis_lo[i], v)
                axis_hi[i] = max(axis_hi[i], v)
    if axis_lo[0] == float("inf"):
        # No front at all (every candidate over_hard_cap); use zero range
        for i in range(4):
            axis_lo[i] = summed_objectives[i]
            axis_hi[i] = summed_objectives[i]
    mean_aspect_dev = sum(aspect_devs) / len(aspect_devs) if aspect_devs else 0.0
    return FixtureRunSummary(
        fixture=fixture_name,
        winner_score=total_score,
        winner_objectives=ObjectiveVector(
            link_clarity=summed_objectives[0],
            label_clarity=summed_objectives[1],
            container_respect=summed_objectives[2],
            canvas_fit=summed_objectives[3],
        ),
        pareto_size=pareto_size_sum,
        pareto_axis_ranges=tuple((axis_lo[i], axis_hi[i]) for i in range(4)),
        winner_aspect_deviation=mean_aspect_dev,
    )


def evaluate_fixture(
    yaml_path: Path,
    fixture_name: str,
    weights: ScoreWeights,
) -> FixtureRunSummary:
    """Production per_fixture_evaluator: in-memory pipeline run."""
    cfg = _load_config_with_weights(yaml_path, weights)
    if cfg.topology_spec is None:
        raise ValueError(f"{yaml_path}: fixture has no topology_spec")
    writer = _RecordingHostWriter()
    TopologyGenerator(writer=writer, tag_prefix="calibrate").generate(cfg.topology_spec)
    hosts = _hosts_to_facts(writer.hosts)
    source = FakeMonitoringSource(hosts=hosts)
    renderer = CapturingMapRenderer()
    pipeline = Pipeline(cfg, source=source, renderer=renderer)
    report = pipeline.run()
    return _aggregate_search_results(fixture_name, list(report.search_history))


def make_evaluator(
    fixtures: dict[str, Path],
) -> Callable[[ScoreWeights, str], FixtureRunSummary]:
    """Return a callable matching CalibrationRunner.per_fixture_evaluator.

    ``fixtures`` maps fixture name -> YAML path.
    """

    def _evaluator(weights: ScoreWeights, fixture_name: str) -> FixtureRunSummary:
        return evaluate_fixture(fixtures[fixture_name], fixture_name, weights)

    return _evaluator
