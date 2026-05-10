"""Sensitivity sweep — perturb each calibrated weight ±pct and observe score deltas.

For each knob in KNOBS:
  - Perturb the weight by ±perturbation_pct (e.g. ±50%)
  - Run explain_fixture for each map in the fixture with perturbed weights
  - Record Δ winner_score per map
  - Detect winner change (proxy: aspect_deviation differs by >0.05 vs baseline)

Output: a SensitivityReport with entries sorted by max |Δ|, plus a
"top knobs per map" summary section.

Public API
----------
run_sensitivity_sweep(fixture_path, *, perturbation_pct) -> SensitivityReport
format_sensitivity_text(report) -> str
format_sensitivity_json(report) -> str
"""

from __future__ import annotations

import dataclasses
import json
import logging
from dataclasses import dataclass
from pathlib import Path

from zabbix_automap.contracts.scoring import ScoreWeights
from zabbix_automap.observability.explain import MapExplain, explain_fixture
from zabbix_automap.observability.knob_registry import KNOBS, knob

logger = logging.getLogger(__name__)

# ── Data contracts ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class PerturbationResult:
    """One knob perturbed in one direction; per-map score deltas + winner-change flags."""

    knob_name: str
    layer: str
    direction: str  # e.g. "-50%" or "+50%"
    perturbed_value: float
    map_deltas: dict[str, float]  # map_name → Δ winner_score
    winner_changed_per_map: dict[str, bool]


@dataclass(frozen=True)
class SensitivityReport:
    """Sensitivity sweep output: baseline + every (knob, direction) perturbation."""

    fixture_name: str
    baseline_scores: dict[str, float]  # map_name → winner_score
    perturbations: tuple[PerturbationResult, ...]


# ── Core sweep ────────────────────────────────────────────────────────────────


def _perturbed_weights(knob_name: str, new_value: float) -> ScoreWeights:
    """Return a ScoreWeights with one field overridden to new_value."""
    return dataclasses.replace(ScoreWeights(), **{knob_name: new_value})


def _map_by_name(maps: tuple[MapExplain, ...]) -> dict[str, MapExplain]:
    return {m.map_name: m for m in maps}


def run_sensitivity_sweep(
    fixture_path: Path,
    *,
    perturbation_pct: float = 0.5,
) -> SensitivityReport:
    """Run baseline + ±pct perturbation per knob; return SensitivityReport.

    Parameters
    ----------
    fixture_path:
        Path to a fixture YAML that contains a ``topology_spec`` block.
    perturbation_pct:
        Fraction to perturb each weight (0.5 = ±50%).  Must be in (0, 1].
    """
    if perturbation_pct <= 0 or perturbation_pct > 1.0:
        raise ValueError(f"perturbation_pct must be in (0, 1], got {perturbation_pct}")

    fixture_name = fixture_path.stem
    logger.info("sensitivity: computing baseline for %s", fixture_name)

    base_explain = explain_fixture(fixture_path, weights=ScoreWeights())
    baseline_scores: dict[str, float] = {m.map_name: m.winner_score for m in base_explain.maps}
    base_maps = _map_by_name(base_explain.maps)

    perturbations: list[PerturbationResult] = []

    for knob_name in KNOBS:
        info = knob(knob_name)

        for direction_label, multiplier in (
            (f"-{perturbation_pct:.0%}", 1.0 - perturbation_pct),
            (f"+{perturbation_pct:.0%}", 1.0 + perturbation_pct),
        ):
            raw_value = info.default * multiplier
            # Clamp to declared range
            clamped_value = max(info.range_lo, min(info.range_hi, raw_value))

            logger.info(
                "sensitivity: %s %s → %.4g (clamped from %.4g)",
                knob_name,
                direction_label,
                clamped_value,
                raw_value,
            )

            weights = _perturbed_weights(knob_name, clamped_value)
            try:
                perturbed_explain = explain_fixture(fixture_path, weights=weights)
            except (ValueError, RuntimeError, KeyError):
                logger.warning(
                    "sensitivity: perturbation failed for %s %s — skipped",
                    knob_name,
                    direction_label,
                    exc_info=True,
                )
                continue

            map_deltas: dict[str, float] = {}
            winner_changed: dict[str, bool] = {}
            for m in perturbed_explain.maps:
                base_score = baseline_scores.get(m.map_name)
                if base_score is None:
                    continue
                map_deltas[m.map_name] = m.winner_score - base_score

                base_map = base_maps.get(m.map_name)
                if base_map is not None:
                    winner_changed[m.map_name] = (
                        abs(m.aspect_deviation - base_map.aspect_deviation) > 0.05
                    )

            perturbations.append(
                PerturbationResult(
                    knob_name=knob_name,
                    layer=info.layer,
                    direction=direction_label,
                    perturbed_value=clamped_value,
                    map_deltas=map_deltas,
                    winner_changed_per_map=winner_changed,
                )
            )

    # Sort by max |Δ| descending
    def _max_abs_delta(p: PerturbationResult) -> float:
        return max((abs(d) for d in p.map_deltas.values()), default=0.0)

    perturbations.sort(key=_max_abs_delta, reverse=True)

    return SensitivityReport(
        fixture_name=fixture_name,
        baseline_scores=baseline_scores,
        perturbations=tuple(perturbations),
    )


# ── Formatters ────────────────────────────────────────────────────────────────


def format_sensitivity_text(report: SensitivityReport) -> str:
    """Markdown-table output with a per-map summary section."""
    lines: list[str] = [f"=== Sensitivity: {report.fixture_name} ===", ""]

    # Baseline summary
    lines.append("Baseline winner scores:")
    for map_name, score in report.baseline_scores.items():
        lines.append(f"  {map_name}: {score:.0f}")
    lines.append("")

    map_names = list(report.baseline_scores.keys())

    if not report.perturbations:
        lines.append("(no perturbation results)")
        return "\n".join(lines)

    # Markdown table header
    header = ["knob", "layer", "direction", "perturbed_value"]
    header.extend(f"Δ {m}" for m in map_names)
    header.append("winner changed?")
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "|".join(["---"] * len(header)) + "|")

    for p in report.perturbations:
        row: list[str] = [p.knob_name, p.layer, p.direction, f"{p.perturbed_value:.3g}"]
        for m in map_names:
            delta = p.map_deltas.get(m, 0.0)
            base = report.baseline_scores.get(m, 0.0)
            pct = (delta / base * 100.0) if base != 0.0 else 0.0
            row.append(f"{delta:+.0f} ({pct:+.1f}%)")
        changes = [m for m, c in p.winner_changed_per_map.items() if c]
        row.append("YES (" + ",".join(changes) + ")" if changes else "no")
        lines.append("| " + " | ".join(row) + " |")

    lines.append("")

    # Top 3 sensitive knobs per map
    lines.append("## Top 3 most sensitive knobs per map")
    for m in map_names:

        def _abs_delta_for_m(p: PerturbationResult, mname: str = m) -> float:
            return abs(p.map_deltas.get(mname, 0.0))

        sorted_entries = sorted(
            report.perturbations,
            key=_abs_delta_for_m,
            reverse=True,
        )
        lines.append(f"- {m}:")
        seen_knobs: set[str] = set()
        shown = 0
        for p in sorted_entries:
            if p.knob_name in seen_knobs:
                continue
            delta = p.map_deltas.get(m, 0.0)
            if abs(delta) < 1.0:
                break
            seen_knobs.add(p.knob_name)
            lines.append(f"  - {p.knob_name} (max |Δ|={abs(delta):.0f}, layer={p.layer})")
            shown += 1
            if shown >= 3:
                break
        if shown == 0:
            lines.append("  (all deltas < 1)")

    return "\n".join(lines)


def format_sensitivity_json(report: SensitivityReport) -> str:
    """JSON dump of the SensitivityReport."""
    return json.dumps(
        {
            "fixture_name": report.fixture_name,
            "baseline_scores": report.baseline_scores,
            "perturbations": [
                {
                    "knob": p.knob_name,
                    "layer": p.layer,
                    "direction": p.direction,
                    "perturbed_value": p.perturbed_value,
                    "map_deltas": p.map_deltas,
                    "winner_changed_per_map": p.winner_changed_per_map,
                }
                for p in report.perturbations
            ],
        },
        indent=2,
    )
