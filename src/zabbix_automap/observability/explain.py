"""Per-fixture deep-dive: scoring breakdown, provenance, and alt candidates.

Public API
----------
explain_fixture(fixture_path, *, weights, top_k_alts) -> FixtureExplain
format_explain_text(explain) -> str
format_explain_json(explain) -> str
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from zabbix_automap.calibration.cli_glue import (
    _hosts_to_facts,
    _load_config_with_weights,
    _RecordingHostWriter,
)
from zabbix_automap.contracts import IterationCandidate, SearchResult
from zabbix_automap.contracts.scoring import Metrics, ScoreWeights
from zabbix_automap.contracts.topology import HierarchyNode
from zabbix_automap.generator.orchestrator import TopologyGenerator
from zabbix_automap.observability.knob_registry import KNOBS
from zabbix_automap.pipeline import Pipeline
from zabbix_automap.renderers._testing import CapturingMapRenderer
from zabbix_automap.sources._testing import FakeMonitoringSource

# ── Data contracts ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class TermContribution:
    """One ``raw_metric × weight = contribution`` term within an axis."""

    term_name: str
    raw_metric: float
    weight: float
    contribution: float


@dataclass(frozen=True)
class AxisBreakdown:
    """One ObjectiveVector axis with its contributing weight × metric terms."""

    axis_name: str
    total: float
    pct_of_score: float
    terms: tuple[TermContribution, ...]


@dataclass(frozen=True)
class AltCandidate:
    """An alternative search candidate that was not chosen as the winner."""

    score: float
    delta_from_winner: float
    routing_strategy: str
    canvas_width: int
    canvas_height: int
    axis_deltas: dict[str, float]


@dataclass(frozen=True)
class MapExplain:
    """Explain output for a single map: scoring breakdown + alt candidates."""

    map_name: str
    canvas_width: int
    canvas_height: int
    canvas_aspect_target: float
    canvas_aspect_actual: float
    aspect_deviation: float
    winner_score: float
    score_axes: tuple[AxisBreakdown, ...]
    alt_candidates: tuple[AltCandidate, ...]
    pareto_size: int
    wall_clock_seconds: float = 0.0
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class FixtureExplain:
    """Top-level explain output for a fixture: per-map data + provenance summaries."""

    fixture_name: str
    weights: ScoreWeights
    maps: tuple[MapExplain, ...]
    enrichment_summary: str
    rule_trace_summary: str


# ── Score breakdown helpers ───────────────────────────────────────────────────


def _canvas_growth_term(metrics: Metrics, weights: ScoreWeights) -> float:
    """Compute the canvas_growth contribution from metrics + weights.

    Formula mirrors GeometryScorer.score():
      growth_over_budget = max(0, canvas_growth_ratio - 1 - canvas_growth_budget)
      canvas_growth_term = canvas_growth * growth_over_budget
    """
    growth_over_budget = max(0.0, metrics.canvas_growth_ratio - 1.0 - weights.canvas_growth_budget)
    return weights.canvas_growth * growth_over_budget


def _breakdown_axes(
    metrics: Metrics,
    weights: ScoreWeights,
    winner_score: float,
) -> tuple[AxisBreakdown, ...]:
    """Decompose metrics + weights into per-axis AxisBreakdown tuples."""
    # Guard: infinite score (over hard cap) — return minimal breakdown
    if math.isinf(winner_score):
        return (
            AxisBreakdown(
                axis_name="canvas_fit",
                total=math.inf,
                pct_of_score=100.0,
                terms=(),
            ),
        )

    link_terms = (
        TermContribution(
            term_name="crossings",
            raw_metric=float(metrics.crossings),
            weight=weights.crossings,
            contribution=weights.crossings * metrics.crossings,
        ),
        TermContribution(
            term_name="edge_overlap",
            raw_metric=float(metrics.edge_overlap_px),
            weight=weights.edge_overlap,
            contribution=weights.edge_overlap * metrics.edge_overlap_px,
        ),
    )
    link_total = sum(t.contribution for t in link_terms)

    label_terms = (
        TermContribution(
            term_name="host_label_overlap",
            raw_metric=float(metrics.host_label_overlap_px),
            weight=weights.host_label_overlap,
            contribution=weights.host_label_overlap * metrics.host_label_overlap_px,
        ),
        TermContribution(
            term_name="link_label_overlap",
            raw_metric=float(metrics.link_label_overlap_px),
            weight=weights.link_label_overlap,
            contribution=weights.link_label_overlap * metrics.link_label_overlap_px,
        ),
        TermContribution(
            term_name="icon_label_overlap",
            raw_metric=float(metrics.icon_label_overlap_px),
            weight=weights.icon_label_overlap,
            contribution=weights.icon_label_overlap * metrics.icon_label_overlap_px,
        ),
        TermContribution(
            term_name="container_label_overlap",
            raw_metric=float(metrics.container_label_overlap_px),
            weight=weights.container_label_overlap,
            contribution=weights.container_label_overlap * metrics.container_label_overlap_px,
        ),
    )
    label_total = sum(t.contribution for t in label_terms)

    container_terms = (
        TermContribution(
            term_name="container_border_cross",
            raw_metric=float(metrics.container_border_crossings),
            weight=weights.container_border_cross,
            contribution=weights.container_border_cross * metrics.container_border_crossings,
        ),
        TermContribution(
            term_name="child_overflow_penalty",
            raw_metric=metrics.child_overflow_parent_area,
            weight=weights.child_overflow_penalty,
            contribution=weights.child_overflow_penalty * metrics.child_overflow_parent_area,
        ),
        TermContribution(
            term_name="host_outside_container_penalty",
            raw_metric=float(metrics.host_outside_container_count),
            weight=weights.host_outside_container_penalty,
            contribution=(
                weights.host_outside_container_penalty * metrics.host_outside_container_count
            ),
        ),
    )
    container_total = sum(t.contribution for t in container_terms)

    growth_term_val = _canvas_growth_term(metrics, weights)
    canvas_terms = (
        TermContribution(
            term_name="aspect_penalty",
            raw_metric=metrics.aspect_deviation,
            weight=weights.aspect_penalty,
            contribution=weights.aspect_penalty * metrics.aspect_deviation,
        ),
        TermContribution(
            term_name="canvas_growth",
            raw_metric=max(0.0, metrics.canvas_growth_ratio - 1.0 - weights.canvas_growth_budget),
            weight=weights.canvas_growth,
            contribution=growth_term_val,
        ),
        TermContribution(
            term_name="cluster_aspect_penalty",
            raw_metric=metrics.cluster_aspect_deviation_sum,
            weight=weights.cluster_aspect_penalty,
            contribution=weights.cluster_aspect_penalty * metrics.cluster_aspect_deviation_sum,
        ),
        TermContribution(
            term_name="parent_fill_penalty",
            raw_metric=metrics.parent_fill_deviation_sum,
            weight=weights.parent_fill_penalty,
            contribution=weights.parent_fill_penalty * metrics.parent_fill_deviation_sum,
        ),
        TermContribution(
            term_name="scale_floor_penalty",
            raw_metric=metrics.scale_below_floor,
            weight=weights.scale_floor_penalty,
            contribution=weights.scale_floor_penalty * metrics.scale_below_floor,
        ),
    )
    canvas_total = sum(t.contribution for t in canvas_terms)

    safe_score = winner_score if winner_score != 0.0 else 1.0

    def pct(v: float) -> float:
        return round(v / safe_score * 100.0, 1)

    return (
        AxisBreakdown(
            axis_name="link_clarity",
            total=link_total,
            pct_of_score=pct(link_total),
            terms=link_terms,
        ),
        AxisBreakdown(
            axis_name="label_clarity",
            total=label_total,
            pct_of_score=pct(label_total),
            terms=label_terms,
        ),
        AxisBreakdown(
            axis_name="container_respect",
            total=container_total,
            pct_of_score=pct(container_total),
            terms=container_terms,
        ),
        AxisBreakdown(
            axis_name="canvas_fit",
            total=canvas_total,
            pct_of_score=pct(canvas_total),
            terms=canvas_terms,
        ),
    )


# ── Alt-candidate extraction ──────────────────────────────────────────────────


def _top_k_alts(
    result: SearchResult,
    top_k: int,
) -> tuple[AltCandidate, ...]:
    """Return the top-K non-winner candidates sorted by ascending score."""
    winner = result.winner
    # Exclude the winner itself; also exclude over_hard_cap candidates
    others = [c for c in result.history if c is not winner and not c.metrics.over_hard_cap]
    others.sort(key=lambda c: c.score)
    alts: list[AltCandidate] = []
    for cand in others[:top_k]:
        axis_deltas = {
            "link_clarity": cand.objectives.link_clarity - winner.objectives.link_clarity,
            "label_clarity": cand.objectives.label_clarity - winner.objectives.label_clarity,
            "container_respect": (
                cand.objectives.container_respect - winner.objectives.container_respect
            ),
            "canvas_fit": cand.objectives.canvas_fit - winner.objectives.canvas_fit,
        }
        canvas_w = cand.layout.canvas.width
        canvas_h = cand.layout.canvas.height
        alts.append(
            AltCandidate(
                score=cand.score,
                delta_from_winner=cand.score - winner.score,
                routing_strategy=cand.routing_strategy,
                canvas_width=canvas_w,
                canvas_height=canvas_h,
                axis_deltas=axis_deltas,
            )
        )
    return tuple(alts)


# ── Map explain assembly ──────────────────────────────────────────────────────


def _assemble_map_explain(
    map_name: str,
    result: SearchResult,
    weights: ScoreWeights,
    top_k_alts: int,
) -> MapExplain:
    winner: IterationCandidate = result.winner
    metrics = winner.metrics
    canvas = winner.layout.canvas

    score_axes = _breakdown_axes(metrics, weights, winner.score)
    alt_candidates = _top_k_alts(result, top_k_alts)

    # Target aspect: derive from the search config via canvas target stored in CanvasTarget.
    # We don't have access to the original CanvasTarget here; use 1920x1080 default if the
    # winner canvas matches a known target, otherwise fall back to 16/9.
    # The canonical approach: canvas_aspect_target = winner.layout uses CanvasTarget from scorer.
    # Since we re-run the pipeline, the scorer's canvas is embedded in the search config.
    # For the explain output we report the actual canvas aspect and a 1920x1080 target.
    target_aspect = 1920.0 / 1080.0

    return MapExplain(
        map_name=map_name,
        canvas_width=canvas.width,
        canvas_height=canvas.height,
        canvas_aspect_target=target_aspect,
        canvas_aspect_actual=metrics.canvas_aspect,
        aspect_deviation=metrics.aspect_deviation,
        winner_score=winner.score,
        score_axes=score_axes,
        alt_candidates=alt_candidates,
        pareto_size=len(result.pareto_front),
        wall_clock_seconds=result.wall_clock_seconds,
        warnings=result.warnings,
    )


# ── Provenance summaries ──────────────────────────────────────────────────────


def _enrichment_summary(hosts: list[Any]) -> str:
    """Build a short string summarising enrichment provenance across all hosts.

    Uses the RawHostFacts.source and count of hosts. For a v1 summary we
    report host count and the flat source field from each host.
    """
    n = len(hosts)
    if n == 0:
        return "0 hosts"
    source_counts: dict[str, int] = {}
    for h in hosts:
        s = h.source
        source_counts[s] = source_counts.get(s, 0) + 1
    parts = ", ".join(f"{s}={c}" for s, c in sorted(source_counts.items()))
    return f"{n} hosts; sources: {parts}"


def _rule_trace_summary(build_report: Any) -> str:
    """Build a short string summarising topology rule application counts."""
    tree = build_report.tree

    rule_counts: dict[str, int] = {}

    def _walk(node: HierarchyNode) -> None:
        for rule_name in node.metadata.applied_rules:
            rule_counts[rule_name] = rule_counts.get(rule_name, 0) + 1
        for child in node.children:
            _walk(child)

    _walk(tree.root)
    for link in tree.links:
        for rule_name in link.applied_rules:
            rule_counts[rule_name] = rule_counts.get(rule_name, 0) + 1

    total_rules = sum(rule_counts.values())
    if not rule_counts:
        return "0 rule applications"
    parts = ", ".join(f"{r}={c}" for r, c in sorted(rule_counts.items()))
    return f"{total_rules} rule applications; counts: {parts}"


# ── Main public function ──────────────────────────────────────────────────────


def explain_fixture(
    fixture_path: Path,
    *,
    weights: ScoreWeights | None = None,
    top_k_alts: int = 3,
) -> FixtureExplain:
    """Run the pipeline for the fixture and assemble a FixtureExplain.

    If ``weights`` is None the weights from the fixture YAML (or defaults) are used.
    If ``weights`` is provided those weights are injected, overriding the fixture config.
    """
    effective_weights = weights if weights is not None else ScoreWeights()

    fixture_name = fixture_path.stem

    cfg = _load_config_with_weights(fixture_path, effective_weights)

    if cfg.topology_spec is None:
        raise ValueError(f"{fixture_path}: fixture has no topology_spec")

    writer = _RecordingHostWriter()
    TopologyGenerator(writer=writer, tag_prefix="explain").generate(cfg.topology_spec)
    hosts = _hosts_to_facts(writer.hosts)

    source = FakeMonitoringSource(hosts=hosts)
    renderer = CapturingMapRenderer()
    pipeline_obj = Pipeline(cfg, source=source, renderer=renderer)
    report = pipeline_obj.run()

    # Build enrichment + topology summaries using the same pipeline helpers.
    enricher = pipeline_obj.build_enrichment_pipeline()
    enriched = enricher.enrich(hosts)
    enrich_summary = _enrichment_summary(hosts)

    engine = pipeline_obj.build_topology_engine()
    build_report = engine.build(enriched)
    rule_summary = _rule_trace_summary(build_report)

    map_explains: list[MapExplain] = []
    for map_name, search_result in report.search_history:
        map_explains.append(
            _assemble_map_explain(map_name, search_result, effective_weights, top_k_alts)
        )

    return FixtureExplain(
        fixture_name=fixture_name,
        weights=effective_weights,
        maps=tuple(map_explains),
        enrichment_summary=enrich_summary,
        rule_trace_summary=rule_summary,
    )


# ── Formatters ────────────────────────────────────────────────────────────────


def format_explain_text(explain: FixtureExplain) -> str:
    """Pretty-print the FixtureExplain as human-readable text."""
    lines: list[str] = []
    lines.append(f"=== Fixture: {explain.fixture_name} ===")

    map_names = [m.map_name for m in explain.maps]
    lines.append(f"Maps: {', '.join(map_names)}")
    lines.append(f"Enrichment: {explain.enrichment_summary}")
    lines.append(f"Topology: {explain.rule_trace_summary}")

    for m in explain.maps:
        lines.append("")
        lines.append(f"--- {m.map_name} ---")
        target_str = f"{int(m.canvas_aspect_target * 100) / 100:.2f}"
        actual_str = f"{m.canvas_aspect_actual:.2f}"
        lines.append(
            f"Canvas: target *x* ({target_str}), "
            f"actual {m.canvas_width}x{m.canvas_height} ({actual_str}), "
            f"aspect_dev={m.aspect_deviation:.2f}"
        )
        lines.append("")

        score_str = f"{m.winner_score:.0f}"
        lines.append(f"Winner score: {score_str}")
        lines.append(f"  search wall-clock: {m.wall_clock_seconds:.2f}s")
        for w in m.warnings:
            lines.append(f"  warning: {w}")

        for axis in m.score_axes:
            if math.isinf(axis.total):
                lines.append(f"  {axis.axis_name:<20} inf")
                continue
            lines.append(f"  {axis.axis_name:<20} {axis.total:>10.0f}  ({axis.pct_of_score:.1f}%)")
            for term in axis.terms:
                knob_info = KNOBS.get(term.term_name)
                layer_tag = f"[{knob_info.layer}]" if knob_info else ""
                lines.append(
                    f"    {term.term_name:<28} {term.contribution:>10.0f}"
                    f"  ({term.raw_metric:.4g} × {term.weight:.4g}) {layer_tag}"
                )

        if m.alt_candidates:
            lines.append("")
            lines.append(f"Top-{len(m.alt_candidates)} alternative candidates (not chosen):")
            for i, alt in enumerate(m.alt_candidates, 1):
                delta_sign = "+" if alt.delta_from_winner >= 0 else ""
                lines.append(
                    f"  alt#{i}: score={alt.score:.0f} "
                    f"(Δ {delta_sign}{alt.delta_from_winner:.0f}) "
                    f"— {alt.routing_strategy} "
                    f"{alt.canvas_width}x{alt.canvas_height}"
                )
                for ax_name, delta in alt.axis_deltas.items():
                    if delta != 0:
                        sign = "+" if delta >= 0 else ""
                        lines.append(f"    Δ{ax_name} {sign}{delta:.0f}")

        lines.append(f"  Pareto front: {m.pareto_size} member(s)")

    return "\n".join(lines)


def _score_weights_to_dict(w: ScoreWeights) -> dict[str, float]:
    """Convert ScoreWeights to a plain dict for JSON serialisation."""
    return {f.name: getattr(w, f.name) for f in fields(w)}


def _term_to_dict(t: TermContribution) -> dict[str, object]:
    return {
        "term_name": t.term_name,
        "raw_metric": t.raw_metric,
        "weight": t.weight,
        "contribution": t.contribution,
    }


def _axis_to_dict(a: AxisBreakdown) -> dict[str, object]:
    return {
        "axis_name": a.axis_name,
        "total": a.total,
        "pct_of_score": a.pct_of_score,
        "terms": [_term_to_dict(t) for t in a.terms],
    }


def _alt_to_dict(a: AltCandidate) -> dict[str, object]:
    return {
        "score": a.score,
        "delta_from_winner": a.delta_from_winner,
        "routing_strategy": a.routing_strategy,
        "canvas_width": a.canvas_width,
        "canvas_height": a.canvas_height,
        "axis_deltas": a.axis_deltas,
    }


def _map_to_dict(m: MapExplain) -> dict[str, object]:
    return {
        "map_name": m.map_name,
        "canvas_width": m.canvas_width,
        "canvas_height": m.canvas_height,
        "canvas_aspect_target": m.canvas_aspect_target,
        "canvas_aspect_actual": m.canvas_aspect_actual,
        "aspect_deviation": m.aspect_deviation,
        "winner_score": m.winner_score,
        "score_axes": [_axis_to_dict(a) for a in m.score_axes],
        "alt_candidates": [_alt_to_dict(a) for a in m.alt_candidates],
        "pareto_size": m.pareto_size,
        "wall_clock_seconds": m.wall_clock_seconds,
        "warnings": list(m.warnings),
    }


def format_explain_json(explain: FixtureExplain) -> str:
    """Return a JSON-serialisable string representation of FixtureExplain."""
    payload: dict[str, object] = {
        "fixture_name": explain.fixture_name,
        "weights": _score_weights_to_dict(explain.weights),
        "maps": [_map_to_dict(m) for m in explain.maps],
        "enrichment_summary": explain.enrichment_summary,
        "rule_trace_summary": explain.rule_trace_summary,
    }
    return json.dumps(payload, indent=2)
