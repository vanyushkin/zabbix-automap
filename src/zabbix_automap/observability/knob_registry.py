"""Self-documenting registry of all calibration knobs.

Doctor heuristics (Phase F2) key off this registry. CI parity test
ensures KNOBS keys match _AXIS_NAMES — adding a new ScoreWeight without
registering it fails the test.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

KnobLayer = Literal["readability", "connectivity", "structure"]


@dataclass(frozen=True)
class KnobInfo:
    """Self-documenting metadata for one calibration knob.

    Doctor heuristics key off ``name`` and ``layer``; ``range_lo`` /
    ``range_hi`` mirror the ``WeightSearchSpace`` bounds; ``default``
    must equal the matching ``ScoreWeights`` field default
    (CI parity test enforces). The two symptom strings are the human-
    readable signals that explain when a knob needs adjustment.
    """

    name: str
    layer: KnobLayer
    default: float
    range_lo: float
    range_hi: float
    symptom_too_low: str
    symptom_too_high: str


KNOBS: dict[str, KnobInfo] = {
    "crossings": KnobInfo(
        name="crossings",
        layer="connectivity",
        default=50.0,
        range_lo=50.0,
        range_hi=1000.0,
        symptom_too_low="lines cross frequently in dense areas",
        symptom_too_high="layout spreads out widely to avoid every crossing — wastes canvas",
    ),
    "host_label_overlap": KnobInfo(
        name="host_label_overlap",
        layer="readability",
        default=0.5,
        range_lo=0.5,
        range_hi=4.0,
        symptom_too_low="host name labels collide horizontally on dense maps",
        symptom_too_high="hosts pushed apart with extra vertical space; bigger canvas",
    ),
    "link_label_overlap": KnobInfo(
        name="link_label_overlap",
        layer="readability",
        default=20.0,
        range_lo=1.0,
        range_hi=20.0,
        symptom_too_low="link-speed labels stack on each other in dense link clusters",
        symptom_too_high="search routes around dense areas, crowding host labels",
    ),
    "icon_label_overlap": KnobInfo(
        name="icon_label_overlap",
        layer="readability",
        default=1.0,
        range_lo=1.0,
        range_hi=20.0,
        symptom_too_low="cloud or gateway icon sits on top of a neighbour's label rect",
        symptom_too_high="icons spread; less compaction in dense subnets",
    ),
    "container_label_overlap": KnobInfo(
        name="container_label_overlap",
        layer="readability",
        default=4.3,
        range_lo=1.0,
        range_hi=16.0,
        symptom_too_low="lines cross container title bars (e.g. 'Frankfurt' text)",
        symptom_too_high="lines route awkwardly to avoid title — bigger gaps",
    ),
    "container_border_cross": KnobInfo(
        name="container_border_cross",
        layer="connectivity",
        default=294.0,
        range_lo=100.0,
        range_hi=2000.0,
        symptom_too_low="lines pierce unrelated container borders",
        symptom_too_high="lines take long detours around containers",
    ),
    "edge_overlap": KnobInfo(
        name="edge_overlap",
        layer="connectivity",
        default=156.0,
        range_lo=10.0,
        range_hi=200.0,
        symptom_too_low="lines lay on top of each other parallel — viewer cannot tell apart",
        symptom_too_high="lines forced apart aggressively even when overlap was minor",
    ),
    "aspect_penalty": KnobInfo(
        name="aspect_penalty",
        layer="structure",
        default=220000.0,
        range_lo=10000.0,
        range_hi=400000.0,
        symptom_too_low=(
            "layout aspect doesn't match canvas (tall layout on widescreen)"
            " — Phase E single-column regression"
        ),
        symptom_too_high=(
            "layout fits canvas but loses readability — cramped icons or weird stretching"
        ),
    ),
    "canvas_growth": KnobInfo(
        name="canvas_growth",
        layer="structure",
        default=1000.0,
        range_lo=1000.0,
        range_hi=10000.0,
        symptom_too_low="canvas inflates beyond target size (canvas_growth_ratio > 1.0)",
        symptom_too_high="layout artificially crammed into target canvas at cost of overlap",
    ),
    "cluster_aspect_penalty": KnobInfo(
        name="cluster_aspect_penalty",
        layer="structure",
        default=990.0,
        range_lo=10.0,
        range_hi=1000.0,
        symptom_too_low="sub-containers come out very wide or very tall (rectangle, not square)",
        symptom_too_high="every sub-container forced toward square; ignores natural content fit",
    ),
    "parent_fill_penalty": KnobInfo(
        name="parent_fill_penalty",
        layer="structure",
        default=10.0,
        range_lo=10.0,
        range_hi=1000.0,
        symptom_too_low="big dead zones inside containers (Phase E iterative regression)",
        symptom_too_high=(
            "children compressed; paired with low aspect_penalty produces single-column layout"
        ),
    ),
    "child_overflow_penalty": KnobInfo(
        name="child_overflow_penalty",
        layer="structure",
        default=100.0,
        range_lo=10.0,
        range_hi=10000.0,
        symptom_too_low=(
            "child containers overflow parent bounds (visual: SPb sticks out of Russia)"
        ),
        symptom_too_high="search rejects layouts with even 1 px containment slack",
    ),
    "host_outside_container_penalty": KnobInfo(
        name="host_outside_container_penalty",
        layer="structure",
        default=50000.0,
        range_lo=1000.0,
        range_hi=200000.0,
        symptom_too_low=(
            "hosts/clouds rendered outside any container (visual: 'router outside parent')"
        ),
        symptom_too_high="search rejects valid right-edge cloud placements",
    ),
    "scale_floor_penalty": KnobInfo(
        name="scale_floor_penalty",
        layer="structure",
        default=2_000_000.0,
        range_lo=100_000.0,
        range_hi=5_000_000.0,
        symptom_too_low=(
            "layouts at scale<0.5 (icons overlap padding) chosen as winner without alarm"
        ),
        symptom_too_high="search rejects valid layouts that need slight scaling-down",
    ),
}


def all_knob_names() -> tuple[str, ...]:
    """Names of every registered knob in canonical order."""
    return tuple(KNOBS.keys())


def knob(name: str) -> KnobInfo:
    """Look up a knob's ``KnobInfo`` by name; raise ``KeyError`` if unknown."""
    if name not in KNOBS:
        raise KeyError(f"unknown knob: {name!r}; known: {tuple(KNOBS)}")
    return KNOBS[name]
