"""GeometryScorer: crossings and aggregate score."""

from __future__ import annotations

import math

import pytest

from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    ScoreWeights,
    ScoringGeometry,
)
from zabbix_automap.layout.scoring import GeometryScorer


def test_zero_crossings_zero_score() -> None:
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(((0, 0), (10, 10)), ((20, 0), (30, 10))),
        canvas_width=1000,
        canvas_height=1000,
    )
    canvas = CanvasTarget(width=1000, height=1000, aspect_tolerance=0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    score, metrics, _ = scorer.score(sg)
    assert metrics.crossings == 0
    assert score == 0.0


def test_one_crossing_adds_w_crossings() -> None:
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(((0, 0), (100, 100)), ((0, 100), (100, 0))),  # X
        canvas_width=1000,
        canvas_height=1000,
    )
    canvas = CanvasTarget(width=1000, height=1000, aspect_tolerance=0.3)
    weights = ScoreWeights(crossings=1000.0)
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, metrics, _ = scorer.score(sg)
    assert metrics.crossings == 1
    assert score == 1000.0


def test_canvas_growth_under_budget_no_penalty() -> None:
    """Up to the configured budget of growth above the *target* canvas
    area is unpenalised (F-10: target-anchored, not first-iteration)."""
    canvas = CanvasTarget(width=1000, height=1000, aspect_tolerance=0.3)
    weights = ScoreWeights(
        crossings=0.0,
        host_label_overlap=0.0,
        link_label_overlap=0.0,
        aspect_penalty=0.0,
        canvas_growth=5000.0,
        canvas_growth_budget=0.30,
        canvas_hard_cap=0.60,
    )
    # target_area = 1_000_000; sg.area = 1_140_000 → growth = 1.14
    # → growth_over_budget = max(0, 1.14 - 1 - 0.30) = 0 → no penalty.
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=1140,
        canvas_height=1000,
    )
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, _, _ = scorer.score(sg)
    assert score == 0.0


def test_canvas_growth_over_budget_penalised() -> None:
    """Growth above the budget (and below the hard cap) is penalised
    linearly against the target canvas area."""
    canvas = CanvasTarget(width=1000, height=1000, aspect_tolerance=10.0)
    weights = ScoreWeights(
        crossings=0.0,
        host_label_overlap=0.0,
        link_label_overlap=0.0,
        aspect_penalty=0.0,
        canvas_growth=5000.0,
        canvas_growth_budget=0.30,
        canvas_hard_cap=0.60,
    )
    # target_area = 1_000_000; sg.area = 1_500_000 → growth = 1.50
    # → growth_over_budget = 1.50 - 1 - 0.30 = 0.20.
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=1500,
        canvas_height=1000,
    )
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, _, _ = scorer.score(sg)
    assert score == pytest.approx(0.20 * 5000.0, abs=10.0)


def test_canvas_growth_above_hard_cap_returns_inf() -> None:
    """Growth above the hard cap is rejected outright (score == inf).

    With ``canvas_hard_cap=0.60`` (current default for the
    target-anchored growth reference), a candidate canvas that exceeds
    the target area by more than 60% is discarded.
    """
    canvas = CanvasTarget(width=1000, height=1000, aspect_tolerance=10.0)
    weights = ScoreWeights(canvas_hard_cap=0.60)
    # target_area = 1_000_000; sg.area = 2_000_000 → growth = 2.00 → past cap.
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=2000,
        canvas_height=1000,
    )
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, metrics, _ = scorer.score(sg)
    assert score == math.inf
    assert metrics.over_hard_cap is True


# ── F-13: scope-aware growth reference ──────────────────────────────────


def test_growth_reference_target_penalises_oversized_canvas() -> None:
    """fit_to_screen scope should reject canvases far larger than target.

    With ``growth_reference='target'`` (the default), an 8 Mpx² canvas
    measured against a ~2 Mpx² target hits the hard cap and returns
    ``inf`` — exactly the desired behaviour for per-client maps where
    the canvas is a fixed viewport.
    """
    canvas = CanvasTarget(1920, 1080, 0.3)
    weights = ScoreWeights(canvas_hard_cap=0.60)
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=4000,
        canvas_height=2000,  # 8 Mpx² vs 2.07 Mpx² target → growth ~3.86
    )
    scorer = GeometryScorer(weights=weights, canvas=canvas, growth_reference="target")
    score, metrics, _ = scorer.score(sg)
    assert metrics.over_hard_cap is True
    assert score == math.inf


def test_growth_reference_iteration_baseline_does_not_penalise_target_size() -> None:
    """fit_to_content scope should NOT reject the canvas just because
    it's much larger than target — content drives canvas size.

    With ``growth_reference='iteration_baseline'`` and the first sample
    used as its own baseline, growth is 1.0 and the cap is not hit.
    """
    canvas = CanvasTarget(1920, 1080, 0.3)
    weights = ScoreWeights(canvas_hard_cap=0.60)
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=4000,
        canvas_height=2000,  # 8 Mpx², much > target — but content-driven, allowed.
    )
    scorer = GeometryScorer(
        weights=weights,
        canvas=canvas,
        growth_reference="iteration_baseline",
    )
    score, metrics, _ = scorer.score(sg, baseline=sg)
    assert metrics.over_hard_cap is False
    # No crossings, no labels; aspect ratio = 2.0, |Δ from 1.78| = 0.22 < 0.3 tol.
    assert score == 0.0


def test_growth_reference_iteration_baseline_first_iteration_no_penalty() -> None:
    """First iteration with no baseline yet → growth=1.0 (self-reference)."""
    canvas = CanvasTarget(1920, 1080, 0.3)
    weights = ScoreWeights(canvas_hard_cap=0.60)
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=5000,
        canvas_height=3000,  # 15 Mpx², 7× target.
    )
    scorer = GeometryScorer(
        weights=weights,
        canvas=canvas,
        growth_reference="iteration_baseline",
    )
    score, metrics, _ = scorer.score(sg, baseline=None)
    assert metrics.over_hard_cap is False
    assert metrics.canvas_growth_ratio == 1.0
    # aspect = 1.667, |Δ| = 0.111 < 0.3 → no aspect penalty either.
    assert score == 0.0


def test_growth_reference_iteration_baseline_subsequent_growth_penalised() -> None:
    """Later candidates 60%+ bigger than the first iteration are still rejected."""
    canvas = CanvasTarget(1920, 1080, 0.3)
    weights = ScoreWeights(canvas_hard_cap=0.60)
    first = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=4000,
        canvas_height=2000,  # 8 Mpx² baseline
    )
    bloated = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=8000,
        canvas_height=3000,  # 24 Mpx² — 3× the baseline → past hard cap of 0.60
    )
    scorer = GeometryScorer(
        weights=weights,
        canvas=canvas,
        growth_reference="iteration_baseline",
    )
    score, metrics, _ = scorer.score(bloated, baseline=first)
    assert metrics.over_hard_cap is True
    assert score == math.inf
