"""J2: Regenerate the auto-managed sections of docs/scoring-knobs.md from
sensitivity sweeps over canonical fixtures.

Hand-written sections (visual symptoms, calibration history, etc.) are
preserved — only sections between AUTO-GENERATED markers are rewritten.

Usage::

    .venv/bin/python -m zabbix_automap.observability.scripts.regen_scoring_knobs_doc
"""

from __future__ import annotations

import logging
import re
import sys
from datetime import date
from pathlib import Path
from typing import TypedDict

from zabbix_automap.observability.knob_registry import KNOBS
from zabbix_automap.observability.sensitivity import SensitivityReport, run_sensitivity_sweep


class _SensitivityRecord(TypedDict):
    """Structured per-knob sensitivity entry consumed by the doc renderer."""

    fixture: str
    max_abs: float
    direction: str


logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_DOC_PATH = Path("docs/scoring-knobs.md")
_FIXTURES_DIR = Path("tests/integration/fixtures")
_CANONICAL_FIXTURES = (
    "visual_topology.yaml",
    "visual_topology_default.yaml",
    "visual_topology_iterative.yaml",
)


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------


def _aggregate_per_knob_sensitivity(
    reports: dict[str, SensitivityReport],
) -> dict[str, _SensitivityRecord]:
    """For each knob, find max |Δ score| and which fixture surfaced it.

    Returns a mapping of ``knob_name → SensitivityRecord``.
    Only knobs that produced a non-zero delta on at least one fixture are
    included; knobs at their clamped bound on all fixtures are absent.
    """
    per_knob: dict[str, _SensitivityRecord] = {}
    for fixture_name, report in reports.items():
        for p in report.perturbations:
            max_abs = max((abs(d) for d in p.map_deltas.values()), default=0.0)
            if max_abs == 0:
                continue
            current = per_knob.get(p.knob_name)
            if current is None or max_abs > current["max_abs"]:
                per_knob[p.knob_name] = _SensitivityRecord(
                    fixture=fixture_name,
                    max_abs=max_abs,
                    direction=p.direction,
                )
    return per_knob


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _render_block(
    knob_name: str,
    sensitivity: _SensitivityRecord | None,
) -> str:
    """Render the auto-generated block content for one knob."""
    today = date.today().isoformat()
    if sensitivity is None:
        return (
            f"**Sensitivity for `{knob_name}` (auto-generated {today})**: "
            "not measurable on canonical fixtures (always at clamped bound)."
        )
    return (
        f"**Sensitivity (auto-generated {today})**:\n"
        f"- Most sensitive fixture: `{sensitivity['fixture']}` "
        f"(max |Δ score| = {sensitivity['max_abs']:.0f}, "
        f"direction {sensitivity['direction']})"
    )


# ---------------------------------------------------------------------------
# Marker insertion / replacement
# ---------------------------------------------------------------------------


def _replace_block(content: str, knob_name: str, new_block: str) -> str:
    """Replace content between BEGIN/END markers for a knob.

    If the markers already exist in *content*, the text between them is
    replaced with *new_block*.  If they are absent, the markers and block
    are appended directly after the knob's ``## <knob_name>`` heading
    section (before the next ``##`` heading or end-of-file).
    """
    begin_tag = f"<!-- BEGIN AUTO-GENERATED: {knob_name} -->"
    end_tag = f"<!-- END AUTO-GENERATED: {knob_name} -->"

    # Fast path: markers already present — replace between them.
    pattern = re.compile(
        rf"(<!-- BEGIN AUTO-GENERATED: {re.escape(knob_name)} -->)(.*?)"
        rf"(<!-- END AUTO-GENERATED: {re.escape(knob_name)} -->)",
        re.DOTALL,
    )
    if pattern.search(content):
        return pattern.sub(rf"\1\n{new_block}\n\3", content)

    # Markers absent — inject them after the knob heading section.
    # We look for "## <knob_name>" followed by any content up to the next
    # "##" heading (or end-of-file), and append the block just before the
    # boundary.
    heading_pattern = re.compile(
        rf"(## {re.escape(knob_name)}\b.*?)(\n(?=##)|\Z)",
        re.DOTALL,
    )
    insert = f"\n\n{begin_tag}\n{new_block}\n{end_tag}\n"
    result, count = heading_pattern.subn(rf"\1{insert}\2", content, count=1)
    if count == 0:
        # Knob heading not found — append at end of file.
        logger.warning(
            "regen_scoring_knobs_doc: heading '## %s' not found in doc; appending at end of file",
            knob_name,
        )
        result = content.rstrip("\n") + f"\n\n## {knob_name}\n{insert}\n"
    return result


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> int:
    """Regenerate auto-generated sections of docs/scoring-knobs.md.

    Returns 0 on success, non-zero on failure.
    """
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")

    print(
        f"Running sensitivity sweep on {len(_CANONICAL_FIXTURES)} fixture(s)...",
        flush=True,
    )

    reports: dict[str, SensitivityReport] = {}
    for fixture_filename in _CANONICAL_FIXTURES:
        fpath = _FIXTURES_DIR / fixture_filename
        stem = fpath.stem
        print(f"  {fixture_filename} ...", flush=True, end="")
        try:
            reports[stem] = run_sensitivity_sweep(fpath)
            print(" done", flush=True)
        except (ValueError, RuntimeError, KeyError, OSError):
            logger.warning(
                "regen_scoring_knobs_doc: sweep failed for %s — skipping",
                fixture_filename,
                exc_info=True,
            )
            print(" SKIPPED (error — see stderr)", flush=True)

    per_knob = _aggregate_per_knob_sensitivity(reports)

    if not _DOC_PATH.exists():
        print(f"ERROR: {_DOC_PATH} not found", file=sys.stderr)
        return 1

    content = _DOC_PATH.read_text(encoding="utf-8")

    for knob_name in KNOBS:
        sensitivity = per_knob.get(knob_name)
        block = _render_block(knob_name, sensitivity)
        content = _replace_block(content, knob_name, block)

    _DOC_PATH.write_text(content, encoding="utf-8")
    print(f"\nUpdated {_DOC_PATH}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
