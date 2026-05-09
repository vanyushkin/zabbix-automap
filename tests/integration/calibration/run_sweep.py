"""Calibration sweep harness.

Runs all 4 strategy-themed visual fixtures with AUTOMAP_DUMP_SVG=1,
reads each fixture's dumped SVG, computes Metrics, scores each
against the baseline.json snapshot, and prints CSV.

Usage:
    .venv/bin/python -m tests.integration.calibration.run_sweep \\
        --baseline tests/integration/calibration/baseline.json \\
        --label "row_gap=2.5"

Special label "baseline" SAVES the metrics to baseline.json instead of
comparing — use this once at the start to capture the reference state.

KNOWN LIMITATION (v1.8.0): ``overlap_pixel_area`` is always 0 against
production Zabbix sysmap output because element labels are baked into
the per-icon ``imgstore.php`` PNG server-side, not emitted as SVG
``<text>``/rect elements. ``canvas_area`` and ``crossing_count``
(counted across all ``<line>`` segments) ARE reliable. M9 calibration
in v1.8 therefore tunes against canvas_area + crossing_count;
overlap-driven tuning is a follow-up that needs a JSON sidecar dump
from the existing Playwright ``_JS_GEOMETRY`` extractor in
``test_visual.py``.

Multi-fixture sequencing: each pytest session writes into the snapshot
directory ``tests/integration/screenshots/latest/`` (cleared at session
start by an autouse fixture), so the harness simply runs each fixture
in its own pytest session and reads ``latest/<stem>.*.svg`` immediately
afterward. No mtime juggling; one fixture's run can't leak SVGs into
the next.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
from pathlib import Path

from tests.integration.calibration.measure_score import (
    Metrics,
    extract_metrics_from_svg,
    score,
)

FIXTURES = (
    "visual_topology.yaml",  # baseline / pre-waypoints density
    "visual_topology_lane.yaml",  # lane_track scenario (~50 hosts admin)
    "visual_topology_gap.yaml",  # gap_fill scenario (~30 hosts per-client)
    "visual_topology_astar.yaml",  # astar scenario (~150 hosts admin)
    "visual_topology_iterative.yaml",  # layout_search.strategy=staged baseline
    "visual_topology_ultrawide.yaml",  # 3440x1440 canvas + staged search
    "visual_topology_multivariant.yaml",  # per_scope_layout_search variants
)

_PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _run_and_measure(name: str, strategy: str | None) -> Metrics | None:
    """Run scripts/test visual on the named fixture and aggregate metrics.

    The snapshot dir ``tests/integration/screenshots/latest/`` is cleared
    by ``test_visual.py``'s session-scoped fixture, so after pytest exits
    every ``<stem>.*.svg`` in that dir came from this run.

    Return code 1 may mean some tests were skipped but SVGs were still
    produced — treat it as partial success. Codes > 1 indicate a
    collection/import error and yield None.

    When ``strategy`` is provided the harness exports
    ``AUTOMAP_LAYOUT_STRATEGY`` so ``conftest.app_config`` overrides the
    fixture's ``output.layout_search.strategy``; this is the mechanism the
    iterative-search before/after sweep uses to compare strategies on the
    same fixtures.
    """
    snapshot_dir = _PROJECT_ROOT / "tests/integration/screenshots/latest"
    env = os.environ.copy()
    env["AUTOMAP_DUMP_SVG"] = "1"
    if strategy is not None:
        env["AUTOMAP_LAYOUT_STRATEGY"] = strategy
    result = subprocess.run(
        ["scripts/test", "visual", "--fixture", name, "-q"],
        check=False,
        env=env,
        cwd=_PROJECT_ROOT,
    )
    if result.returncode not in (0, 1):
        return None
    stem = name.replace(".yaml", "")
    fresh_svgs = list(snapshot_dir.glob(f"{stem}.*.svg"))
    if not fresh_svgs:
        return None
    total_canvas = 0
    total_overlap = 0
    total_crossings = 0
    for svg_path in fresh_svgs:
        m = extract_metrics_from_svg(svg_path.read_text(encoding="utf-8"))
        total_canvas += m.canvas_area
        total_overlap += m.overlap_pixel_area
        total_crossings += m.crossing_count
    return Metrics(
        canvas_area=total_canvas,
        overlap_pixel_area=total_overlap,
        crossing_count=total_crossings,
    )


def _save_baseline(baselines: dict[str, dict[str, int]], path: Path) -> None:
    path.write_text(json.dumps(baselines, indent=2, sort_keys=True), encoding="utf-8")


def _load_baseline(path: Path) -> dict[str, dict[str, int]]:
    if not path.exists():
        return {}
    raw: dict[str, dict[str, int]] = json.loads(path.read_text(encoding="utf-8"))
    return raw


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run all 4 visual fixtures and print calibration CSV."
    )
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument(
        "--label",
        default="default",
        help="Label for this run; use 'baseline' to SAVE rather than compare.",
    )
    parser.add_argument(
        "--strategy",
        choices=("staged", "smart", "off"),
        default=None,
        help=(
            "Override output.layout_search.strategy on every fixture via "
            "AUTOMAP_LAYOUT_STRATEGY. Unset = use whatever each fixture YAML "
            "(or its default) configures."
        ),
    )
    args = parser.parse_args()

    is_baseline_capture = args.label == "baseline"
    baselines: dict[str, dict[str, int]] = (
        {} if is_baseline_capture else _load_baseline(args.baseline)
    )
    if not is_baseline_capture and not baselines:
        print(
            "ERROR: baseline.json is empty. Run with --label baseline first.",
            file=sys.stderr,
        )
        return 2

    captured: dict[str, dict[str, int]] = {}
    print("label,fixture,canvas,overlap,crossings,score")
    scores: list[float] = []

    for fx in FIXTURES:
        m = _run_and_measure(fx, args.strategy)
        if m is None:
            print(f"{args.label},{fx},N/A,N/A,N/A,N/A")
            continue
        captured[fx] = {
            "canvas_area": m.canvas_area,
            "overlap_pixel_area": m.overlap_pixel_area,
            "crossing_count": m.crossing_count,
        }
        if is_baseline_capture:
            print(f"{args.label},{fx},{m.canvas_area},{m.overlap_pixel_area},{m.crossing_count},0")
        else:
            base = Metrics(
                **baselines.get(
                    fx,
                    {"canvas_area": 0, "overlap_pixel_area": 0, "crossing_count": 0},
                )
            )
            s = score(m, baseline=base)
            scores.append(s)
            print(
                f"{args.label},{fx},{m.canvas_area},{m.overlap_pixel_area}"
                f",{m.crossing_count},{s:.1f}"
            )

    if is_baseline_capture:
        _save_baseline(captured, args.baseline)
        print(f"# wrote {len(captured)} fixtures to {args.baseline}", file=sys.stderr)
    elif scores:
        print(f"{args.label},MEAN,-,-,-,{statistics.mean(scores):.1f}")
        print(f"{args.label},WORST,-,-,-,{max(scores):.1f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
