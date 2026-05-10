"""M2: metric correlation investigation across canonical fixtures.

Runs sensitivity sweep on canonical fixtures, builds a correlation matrix
between calibration knobs based on Δscore vectors, identifies high-correlation
pairs, and reports per-knob "uniqueness" (does this knob fire alone on any
fixture vs always paired with another?).

CRITICAL: this is analytical only — no metric is removed, no default is
changed. Output informs future algorithmic work.

Excluded knobs (safety nets, no correlation signal): child_overflow_penalty,
host_outside_container_penalty, scale_floor_penalty.

Usage::

    scripts/scoring-correlation                  # text report
    scripts/scoring-correlation --json           # machine-readable
    scripts/scoring-correlation --output X.md    # save to file
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import TypedDict

from zabbix_automap.observability.knob_registry import KNOBS
from zabbix_automap.observability.sensitivity import SensitivityReport, run_sensitivity_sweep

# Calibration knobs (excluding safety-net metrics that are 0 on healthy fixtures)
_SAFETY_NETS = frozenset(
    {
        "child_overflow_penalty",
        "host_outside_container_penalty",
        "scale_floor_penalty",
    }
)

_FIXTURES_DIR = Path("tests/integration/fixtures")
_CANONICAL_FIXTURES = (
    "visual_topology.yaml",
    "visual_topology_default.yaml",
    "visual_topology_iterative.yaml",
    "visual_topology_multivariant.yaml",
    "visual_topology_lane.yaml",
    "visual_topology_gap.yaml",
    "visual_topology_astar.yaml",
)


class KnobImpact(TypedDict):
    """Per-fixture impact vector for one knob."""

    knob_name: str
    fixture_deltas: dict[str, float]  # fixture_name → max |Δ score| across maps


def _knob_impact_vectors(reports: dict[str, SensitivityReport]) -> list[KnobImpact]:
    """For each calibration knob, collect [fixture_name → max_abs_delta]."""
    out: list[KnobImpact] = []
    for knob_name in KNOBS:
        if knob_name in _SAFETY_NETS:
            continue  # exclude safety-net metrics
        fixture_deltas: dict[str, float] = {}
        for fixture_name, report in reports.items():
            max_d = 0.0
            for p in report.perturbations:
                if p.knob_name != knob_name:
                    continue
                for d in p.map_deltas.values():
                    max_d = max(max_d, abs(d))
            fixture_deltas[fixture_name] = max_d
        out.append(KnobImpact(knob_name=knob_name, fixture_deltas=fixture_deltas))
    return out


def _pearson(xs: list[float], ys: list[float]) -> float:
    """Pearson correlation coefficient. Returns 0.0 if either vector is zero or constant."""
    n = len(xs)
    if n < 2:
        return 0.0
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    var_x = sum((x - mx) ** 2 for x in xs)
    var_y = sum((y - my) ** 2 for y in ys)
    if var_x == 0 or var_y == 0:
        return 0.0
    return num / math.sqrt(var_x * var_y)


def _correlation_matrix(impacts: list[KnobImpact]) -> dict[tuple[str, str], float]:
    """Pairwise Pearson correlation between knob impact vectors."""
    fixtures = sorted({fn for k in impacts for fn in k["fixture_deltas"]})
    matrix: dict[tuple[str, str], float] = {}
    for i, ka in enumerate(impacts):
        for kb in impacts[i:]:
            xs = [ka["fixture_deltas"].get(f, 0.0) for f in fixtures]
            ys = [kb["fixture_deltas"].get(f, 0.0) for f in fixtures]
            r = _pearson(xs, ys)
            matrix[(ka["knob_name"], kb["knob_name"])] = r
    return matrix


def _format_report(
    impacts: list[KnobImpact],
    matrix: dict[tuple[str, str], float],
    threshold_high: float = 0.85,
    threshold_low: float = 0.30,
) -> str:
    """Markdown text report."""
    lines: list[str] = []
    lines.append("# Phase M2 — metric correlation investigation\n")
    lines.append("**Generated**: from `scripts/scoring-correlation`")
    lines.append("")
    lines.append("## Method\n")
    lines.append(
        "For each calibration knob, the sensitivity sweep produces a per-fixture max |Δ score|."
    )
    lines.append(
        "This vector across canonical fixtures characterises the knob's behaviour. We then"
    )
    lines.append("compute pairwise Pearson correlation. High correlation = knobs fire together on")
    lines.append("the same fixtures (candidate for redundancy investigation, NOT removal).")
    lines.append("")
    lines.append("**Note**: Pearson correlation on n=7 fixtures is indicative, not conclusive.")
    lines.append("Results should be treated as hypotheses to verify visually, not facts.")
    lines.append("")
    lines.append("**Excluded knobs** (safety-net metrics, zero on canonical fixtures):")
    for n in sorted(_SAFETY_NETS):
        lines.append(f"- `{n}`")
    lines.append("")

    # Per-knob impact table
    lines.append("## Per-knob impact vectors\n")
    lines.append("Max |Δ score| per fixture when knob perturbed ±50%:")
    lines.append("")
    fixtures = sorted({fn for k in impacts for fn in k["fixture_deltas"]})
    header = ["knob"] + [f.replace("visual_topology", "vt") for f in fixtures]
    lines.append("| " + " | ".join(header) + " |")
    lines.append("| " + " | ".join(["---"] * len(header)) + " |")
    for k in impacts:
        row = [f"`{k['knob_name']}`"]
        for f in fixtures:
            row.append(f"{k['fixture_deltas'].get(f, 0.0):.0f}")
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")

    # High-correlation pairs
    lines.append(f"## High-correlation pairs (r ≥ {threshold_high})\n")
    high_pairs = [(a, b, r) for (a, b), r in matrix.items() if a != b and r >= threshold_high]
    high_pairs.sort(key=lambda t: -t[2])
    if high_pairs:
        lines.append(
            "These knob pairs move together across fixtures — they may be measuring related"
        )
        lines.append(
            "visual signals. **Not necessarily redundant** — verify by checking"
            " 'fires alone' below."
        )
        lines.append("")
        lines.append("| Knob A | Knob B | Pearson r |")
        lines.append("|---|---|---|")
        for a, b, r in high_pairs:
            lines.append(f"| `{a}` | `{b}` | {r:.3f} |")
    else:
        lines.append("None — every knob is uniquely informative on canonical fixtures.")
    lines.append("")

    # Low-correlation (uniquely useful) knobs
    lines.append(f"## Uniquely informative knobs (no pair r > {threshold_low})\n")
    knob_names = [k["knob_name"] for k in impacts]
    unique = []
    for name in knob_names:
        max_r = max(
            (matrix[(a, b)] for (a, b) in matrix if (a == name or b == name) and a != b),
            default=0.0,
        )
        if max_r < threshold_low:
            unique.append((name, max_r))
    if unique:
        lines.append(
            "These knobs have low correlation with all others —"
            " each captures a distinct visual signal."
        )
        lines.append("")
        for name, r in sorted(unique, key=lambda t: t[1]):
            lines.append(f"- `{name}` (max r with any other = {r:.3f})")
    else:
        lines.append(
            "All knobs share at least moderate correlation with one other"
            " — none stands fully alone."
        )
    lines.append("")

    # "Fires alone" analysis
    lines.append("## 'Fires alone' check\n")
    lines.append("For each high-correlation pair, identify fixtures where ONE fires meaningfully")
    lines.append(
        "(>10% of its max impact) but the OTHER doesn't. If such a fixture exists, the knobs"
    )
    lines.append("are NOT redundant — both are needed to capture cases where they diverge.")
    lines.append("")
    impact_by_knob = {k["knob_name"]: k["fixture_deltas"] for k in impacts}
    for a, b, r in high_pairs[:10]:  # top-10 by correlation
        a_max = max(impact_by_knob[a].values(), default=0.0)
        b_max = max(impact_by_knob[b].values(), default=0.0)
        if a_max == 0 or b_max == 0:
            continue
        a_threshold = 0.1 * a_max
        b_threshold = 0.1 * b_max
        a_alone = []
        b_alone = []
        fixtures_seen = set(impact_by_knob[a]) | set(impact_by_knob[b])
        for f in fixtures_seen:
            ai = impact_by_knob[a].get(f, 0.0)
            bi = impact_by_knob[b].get(f, 0.0)
            if ai > a_threshold and bi < 0.05 * b_max:
                a_alone.append(f)
            if bi > b_threshold and ai < 0.05 * a_max:
                b_alone.append(f)
        lines.append(f"### `{a}` vs `{b}` (r={r:.3f})")
        if a_alone:
            lines.append(f"- `{a}` fires alone on: {', '.join(sorted(a_alone))}")
        if b_alone:
            lines.append(f"- `{b}` fires alone on: {', '.join(sorted(b_alone))}")
        if not a_alone and not b_alone:
            lines.append("- always paired — strong redundancy candidate (verify in future work)")
        lines.append("")

    if not high_pairs:
        lines.append("No high-correlation pairs — 'fires alone' check not applicable.")
        lines.append("")

    # Recommendations (NOT removals)
    lines.append("## Recommendations\n")
    lines.append("**This report does NOT recommend removing any metric.** Metrics added across")
    lines.append("phases A-L each capture a specific visual symptom; removal needs human review +")
    lines.append("visual verification, not just correlation data.")
    lines.append("")
    lines.append("Use this report as INPUT for:")
    lines.append(
        "1. **Future calibration**: high-correlated knobs may not need independent search ranges —"
    )
    lines.append("   could be tuned together via a derived parameter.")
    lines.append(
        "2. **Algorithmic work** (next phase): if two knobs always fire together, the underlying"
    )
    lines.append("   layout/routing logic might benefit from a unified treatment.")
    lines.append(
        "3. **Documentation**: knobs that 'fire alone' should have especially clear visual symptoms"
    )
    lines.append("   in `docs/scoring-knobs.md` since each is uniquely needed.")
    lines.append("")
    return "\n".join(lines)


def _format_json(
    impacts: list[KnobImpact],
    matrix: dict[tuple[str, str], float],
) -> str:
    return json.dumps(
        {
            "impacts": impacts,
            "correlation_matrix": [
                {"knob_a": a, "knob_b": b, "pearson_r": r} for (a, b), r in matrix.items() if a != b
            ],
            "excluded_safety_nets": sorted(_SAFETY_NETS),
        },
        indent=2,
    )


def main(argv: list[str] | None = None) -> int:
    """Entry point for the scoring-correlation CLI."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="machine-readable JSON output")
    parser.add_argument(
        "--output", type=Path, default=None, help="write report to file (default: stdout)"
    )
    parser.add_argument("--threshold-high", type=float, default=0.85)
    parser.add_argument("--threshold-low", type=float, default=0.30)
    args = parser.parse_args(argv)

    print("Running sensitivity sweep on canonical fixtures...", flush=True)
    reports: dict[str, SensitivityReport] = {}
    for f in _CANONICAL_FIXTURES:
        fpath = _FIXTURES_DIR / f
        if not fpath.exists():
            print(f"  SKIP {f}: not found", flush=True)
            continue
        print(f"  {f}...", end="", flush=True)
        try:
            reports[fpath.stem] = run_sensitivity_sweep(fpath)
            print(" done", flush=True)
        except (ValueError, RuntimeError, KeyError, OSError) as e:
            print(f" FAILED: {e}", flush=True)

    impacts = _knob_impact_vectors(reports)
    matrix = _correlation_matrix(impacts)

    if args.json:
        text = _format_json(impacts, matrix)
    else:
        text = _format_report(impacts, matrix, args.threshold_high, args.threshold_low)

    if args.output:
        args.output.write_text(text, encoding="utf-8")
        print(f"\nReport written to {args.output}", flush=True)
    else:
        print("\n" + text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
