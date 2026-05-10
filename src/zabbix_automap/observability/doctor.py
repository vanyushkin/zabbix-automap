"""`doctor` — heuristic health check layered over `explain`.

Translates raw metric values into actionable suggestions, each pointing
at a specific knob to adjust. Heuristics are keyed off the KNOBS registry.

Public API
----------
diagnose(explain: FixtureExplain) -> tuple[Diagnosis, ...]
format_doctor_text(diagnoses: tuple[Diagnosis, ...]) -> str
format_doctor_json(diagnoses: tuple[Diagnosis, ...]) -> str
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal

from zabbix_automap.observability.explain import (
    AxisBreakdown,
    FixtureExplain,
    MapExplain,
    TermContribution,
)
from zabbix_automap.observability.knob_registry import KNOBS, knob

# ── Thresholds ────────────────────────────────────────────────────────────────
# Keeping these as module-level constants makes them easy to adjust and
# review without hunting through function bodies.

# aspect_deviation > this → error (layout is visually wrong)
_ASPECT_ERROR_THRESHOLD: float = 0.5

# aspect_deviation > this → warning (borderline; might be acceptable)
_ASPECT_WARN_THRESHOLD: float = 0.3

# axis.pct_of_score > this → "dominant axis" warning
_DOMINANT_AXIS_PCT_THRESHOLD: float = 70.0

# host_label_overlap_px > this → warning (labels visually collide)
_HOST_LABEL_OVERLAP_PX_THRESHOLD: float = 5000.0

# link_label_overlap_px > this → warning (speed labels stack)
_LINK_LABEL_OVERLAP_PX_THRESHOLD: float = 1000.0

# canvas_growth raw metric (growth_over_budget) > this → warning
_CANVAS_GROWTH_THRESHOLD: float = 0.5

# pareto_size <= this → "pareto collapsed" warning
_PARETO_COLLAPSE_SIZE: int = 1

# ── Data contract ─────────────────────────────────────────────────────────────

Severity = Literal["info", "warning", "error"]


@dataclass(frozen=True)
class Diagnosis:
    """One heuristic diagnosis for a single map.

    ``severity`` orders the output (info < warning < error). ``summary``
    is the human-readable observation. ``suggested_knob`` (when set)
    references a key in ``KNOBS``; ``suggested_action`` describes the
    direction and magnitude of the recommended adjustment.
    """

    severity: Severity
    map_name: str
    summary: str
    suggested_knob: str | None
    suggested_action: str | None


# ── Heuristics ────────────────────────────────────────────────────────────────


def _diagnose_aspect(m: MapExplain) -> list[Diagnosis]:
    """Aspect mismatch heuristics.

    Fires at two levels:
    - error  when aspect_deviation > _ASPECT_ERROR_THRESHOLD (0.5)
    - warning when aspect_deviation > _ASPECT_WARN_THRESHOLD  (0.3)
    """
    if m.aspect_deviation > _ASPECT_ERROR_THRESHOLD:
        current_default = knob("aspect_penalty").default
        return [
            Diagnosis(
                severity="error",
                map_name=m.map_name,
                summary=(
                    f"aspect_deviation={m.aspect_deviation:.2f} > {_ASPECT_ERROR_THRESHOLD} — "
                    f"layout aspect {m.canvas_aspect_actual:.2f} is far from canvas target "
                    f"{m.canvas_aspect_target:.2f}"
                ),
                suggested_knob="aspect_penalty",
                suggested_action=(
                    f"bump 1.5-2x (current default {current_default}); "
                    "consider rerunning calibration with higher --canvas-aspect-penalty"
                ),
            )
        ]
    if m.aspect_deviation > _ASPECT_WARN_THRESHOLD:
        return [
            Diagnosis(
                severity="warning",
                map_name=m.map_name,
                summary=(
                    f"aspect_deviation={m.aspect_deviation:.2f} above tolerance "
                    f"{_ASPECT_WARN_THRESHOLD} (borderline)"
                ),
                suggested_knob="aspect_penalty",
                suggested_action="bump ~1.2x if visually unacceptable",
            )
        ]
    return []


def _diagnose_dominant_axis(m: MapExplain) -> list[Diagnosis]:
    """If a single axis contributes >_DOMINANT_AXIS_PCT_THRESHOLD% of score, surface that."""
    if m.winner_score == 0.0:
        return []
    out: list[Diagnosis] = []
    for axis in m.score_axes:
        if axis.pct_of_score <= _DOMINANT_AXIS_PCT_THRESHOLD:
            continue
        biggest_term = _biggest_term(axis)
        term_info = ""
        if biggest_term is not None:
            term_info = (
                f" Biggest term: {biggest_term.term_name} "
                f"(contributes {biggest_term.contribution:.0f}: "
                f"raw {biggest_term.raw_metric:.4g} x weight {biggest_term.weight:.4g})"
            )
        out.append(
            Diagnosis(
                severity="warning",
                map_name=m.map_name,
                summary=(
                    f"{axis.axis_name} dominates score ({axis.pct_of_score:.1f}%).{term_info}"
                ),
                suggested_knob=biggest_term.term_name if biggest_term is not None else None,
                suggested_action=(
                    "if value seems off, the suggested knob is the dominant lever for this axis"
                ),
            )
        )
    return out


def _diagnose_label_collisions(m: MapExplain) -> list[Diagnosis]:
    """High label-overlap raw metrics indicate crowded labels."""
    label_axis = next((a for a in m.score_axes if a.axis_name == "label_clarity"), None)
    if label_axis is None:
        return []
    out: list[Diagnosis] = []
    for term in label_axis.terms:
        if (
            term.term_name == "host_label_overlap"
            and term.raw_metric > _HOST_LABEL_OVERLAP_PX_THRESHOLD
        ):
            out.append(
                Diagnosis(
                    severity="warning",
                    map_name=m.map_name,
                    summary=(
                        f"host labels overlap by {term.raw_metric:.0f} px² "
                        f"(threshold {_HOST_LABEL_OVERLAP_PX_THRESHOLD:.0f} px²)"
                    ),
                    suggested_knob="host_label_overlap",
                    suggested_action="bump 1.5-2x if visually severe",
                )
            )
        if (
            term.term_name == "link_label_overlap"
            and term.raw_metric > _LINK_LABEL_OVERLAP_PX_THRESHOLD
        ):
            out.append(
                Diagnosis(
                    severity="warning",
                    map_name=m.map_name,
                    summary=(
                        f"link-speed labels overlap by {term.raw_metric:.0f} px² "
                        f"(threshold {_LINK_LABEL_OVERLAP_PX_THRESHOLD:.0f} px²)"
                    ),
                    suggested_knob="link_label_overlap",
                    suggested_action=(
                        "bump 1.5x if visually severe; "
                        "but watch for regression where bumping crowds host labels"
                    ),
                )
            )
    return out


def _diagnose_canvas_growth(m: MapExplain) -> list[Diagnosis]:
    """Canvas inflated significantly beyond the growth budget."""
    canvas_fit = next((a for a in m.score_axes if a.axis_name == "canvas_fit"), None)
    if canvas_fit is None:
        return []
    growth_term = next((t for t in canvas_fit.terms if t.term_name == "canvas_growth"), None)
    if growth_term is None or growth_term.raw_metric < _CANVAS_GROWTH_THRESHOLD:
        return []
    return [
        Diagnosis(
            severity="warning",
            map_name=m.map_name,
            summary=(
                f"canvas grew by ~{growth_term.raw_metric * 100:.0f}% "
                "beyond the canvas_growth_budget"
            ),
            suggested_knob="canvas_growth",
            suggested_action=(
                "bump if visual canvas is too large; "
                "or accept if topology genuinely needs the space"
            ),
        )
    ]


def _diagnose_pareto_health(m: MapExplain) -> list[Diagnosis]:
    """Pareto front too small suggests the search is not exploring trade-offs."""
    if m.pareto_size <= _PARETO_COLLAPSE_SIZE:
        return [
            Diagnosis(
                severity="warning",
                map_name=m.map_name,
                summary=(
                    f"Pareto front collapsed to size {m.pareto_size} — "
                    "search may not be exploring trade-offs"
                ),
                suggested_knob=None,
                suggested_action=(
                    "check that search budget is reasonable; "
                    "check that ScoreWeights aren't pinning a single dimension"
                ),
            )
        ]
    return []


def _diagnose_scale_floor(m: MapExplain) -> list[Diagnosis]:
    """G5: layout scale below 0.5 means icons overlap their padding — unreadable."""
    canvas_axis = next((a for a in m.score_axes if a.axis_name == "canvas_fit"), None)
    if canvas_axis is None:
        return []
    floor_term = next((t for t in canvas_axis.terms if t.term_name == "scale_floor_penalty"), None)
    if floor_term is None or floor_term.raw_metric <= 0:
        return []
    inferred_scale = 0.5 - floor_term.raw_metric
    return [
        Diagnosis(
            severity="error",
            map_name=m.map_name,
            summary=(
                f"layout scale ≈ {inferred_scale:.2f} (below 0.5 floor); "
                f"icons overlap their padding — map is unreadable"
            ),
            suggested_knob="scale_floor_penalty",
            suggested_action=(
                "increase canvas dimensions OR set canvas_strategy='fit_to_content' "
                "OR reduce topology scope (split into per-client maps). "
                "Bumping the knob does NOT fix root cause."
            ),
        )
    ]


def _diagnose_overflow(m: MapExplain) -> list[Diagnosis]:
    """G2: element-position overflow heuristics — these should be 0 in healthy layouts.

    Fires at ERROR severity when either G2 metric is non-zero. Unlike the
    label/link heuristics (which have tunable thresholds), overflow should
    never occur in a correct layout: any non-zero value is a layout geometry
    bug, not a calibration issue.
    """
    cr_axis = next((a for a in m.score_axes if a.axis_name == "container_respect"), None)
    if not cr_axis:
        return []
    out: list[Diagnosis] = []
    for term in cr_axis.terms:
        if term.term_name == "child_overflow_penalty" and term.raw_metric > 0:
            out.append(
                Diagnosis(
                    severity="error",
                    map_name=m.map_name,
                    summary=(
                        f"child container overflow: {term.raw_metric:.0f} px² of children "
                        "extending outside their parent's bounds"
                    ),
                    suggested_knob="child_overflow_penalty",
                    suggested_action=(
                        "this is a layout bug, not a knob issue — "
                        "investigate geometry accounting in adaptive.py"
                    ),
                )
            )
        if term.term_name == "host_outside_container_penalty" and term.raw_metric > 0:
            out.append(
                Diagnosis(
                    severity="error",
                    map_name=m.map_name,
                    summary=(f"{int(term.raw_metric)} hosts/clouds placed outside any container"),
                    suggested_knob="host_outside_container_penalty",
                    suggested_action=(
                        "check geometry_hint right-edge placements; "
                        "city.width may need to extend to include edge clouds"
                    ),
                )
            )
    return out


# ── Helpers ───────────────────────────────────────────────────────────────────


def _biggest_term(axis: AxisBreakdown) -> TermContribution | None:
    """Return the term with the largest contribution, or None if empty."""
    terms = axis.terms
    if not terms:
        return None
    return max(terms, key=lambda t: t.contribution)


# ── Public API ────────────────────────────────────────────────────────────────

# Expose KNOBS at module level for convenience (importing modules can reference
# the registry without an extra import).
__all__ = [
    "Diagnosis",
    "diagnose",
    "format_doctor_json",
    "format_doctor_text",
    "KNOBS",
]


def diagnose(explain: FixtureExplain) -> tuple[Diagnosis, ...]:
    """Run all heuristics over the explain output and return a tuple of Diagnosis."""
    diagnoses: list[Diagnosis] = []
    for m in explain.maps:
        diagnoses.extend(_diagnose_aspect(m))
        diagnoses.extend(_diagnose_dominant_axis(m))
        diagnoses.extend(_diagnose_label_collisions(m))
        diagnoses.extend(_diagnose_canvas_growth(m))
        diagnoses.extend(_diagnose_pareto_health(m))
        diagnoses.extend(_diagnose_overflow(m))
        diagnoses.extend(_diagnose_scale_floor(m))
    return tuple(diagnoses)


def format_doctor_text(diagnoses: tuple[Diagnosis, ...]) -> str:
    """Pretty-printed text with severity icon, map name, summary and suggestion."""
    if not diagnoses:
        return "✓ All clear: no warnings."
    icon: dict[str, str] = {"info": "ℹ", "warning": "⚠", "error": "✗"}
    lines: list[str] = []
    for d in diagnoses:
        lines.append(f"{icon[d.severity]} [{d.map_name}] {d.summary}")
        if d.suggested_knob and d.suggested_action:
            lines.append(f"   → knob `{d.suggested_knob}`: {d.suggested_action}")
        elif d.suggested_action:
            lines.append(f"   → {d.suggested_action}")
    return "\n".join(lines)


def format_doctor_json(diagnoses: tuple[Diagnosis, ...]) -> str:
    """JSON dump for tooling."""
    return json.dumps(
        [
            {
                "severity": d.severity,
                "map_name": d.map_name,
                "summary": d.summary,
                "suggested_knob": d.suggested_knob,
                "suggested_action": d.suggested_action,
            }
            for d in diagnoses
        ],
        indent=2,
    )
