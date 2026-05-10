"""Phase G5: scale_floor_penalty — catastrophic penalty when layout scale < 0.5.

Tests verify:
1. ``scale_below_floor`` metric is 0 when scale >= 0.5.
2. ``scale_below_floor`` is max(0, 0.5 - scale) when scale < 0.5.
3. The metric propagates into the ``canvas_fit`` axis in GeometryScorer.score().
"""

from __future__ import annotations

from zabbix_automap.contracts.scoring import CanvasTarget, Metrics, ScoreWeights, ScoringGeometry
from zabbix_automap.layout.scoring import GeometryScorer

# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_sg(*, layout_scale: float = 1.0) -> ScoringGeometry:
    """Minimal ScoringGeometry with controlled layout_scale.

    All counts are zero so every metric except the scale-derived one
    is zero too, isolating the scale_below_floor contribution.
    """
    return ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=1920,
        canvas_height=1080,
        layout_scale=layout_scale,
    )


def _score_sg(sg: ScoringGeometry) -> tuple[float, Metrics]:
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=CanvasTarget())
    score, metrics, _ = scorer.score(sg)
    return score, metrics


# ── scale_below_floor = 0 when scale >= 0.5 ──────────────────────────────────


def test_scale_floor_zero_when_scale_at_floor() -> None:
    """scale=0.5 is exactly at the floor — metric must be 0.0."""
    sg = _make_sg(layout_scale=0.5)
    _, metrics = _score_sg(sg)
    assert metrics.scale_below_floor == 0.0


def test_scale_floor_zero_when_scale_above_floor() -> None:
    """scale=1.0 (normal large-canvas layout) — metric must be 0.0."""
    sg = _make_sg(layout_scale=1.0)
    _, metrics = _score_sg(sg)
    assert metrics.scale_below_floor == 0.0


def test_scale_floor_zero_when_scale_well_above_floor() -> None:
    """scale=2.5 (small topology on large canvas) — metric must be 0.0."""
    sg = _make_sg(layout_scale=2.5)
    _, metrics = _score_sg(sg)
    assert metrics.scale_below_floor == 0.0


# ── scale_below_floor > 0 when scale < 0.5 ───────────────────────────────────


def test_scale_floor_positive_when_scale_below_half() -> None:
    """scale=0.23 → metric = 0.5 - 0.23 = 0.27 (the test-client fixture case)."""
    sg = _make_sg(layout_scale=0.23)
    _, metrics = _score_sg(sg)
    assert abs(metrics.scale_below_floor - 0.27) < 1e-9, (
        f"expected 0.27, got {metrics.scale_below_floor}"
    )


def test_scale_floor_positive_when_scale_zero() -> None:
    """scale=0.0 (degenerate) → metric = 0.5 (capped from below at 0 by max)."""
    sg = _make_sg(layout_scale=0.0)
    _, metrics = _score_sg(sg)
    assert abs(metrics.scale_below_floor - 0.5) < 1e-9


def test_scale_floor_positive_when_scale_slightly_below_half() -> None:
    """scale=0.49 → metric = 0.01."""
    sg = _make_sg(layout_scale=0.49)
    _, metrics = _score_sg(sg)
    assert abs(metrics.scale_below_floor - 0.01) < 1e-9


# ── canvas_fit axis carries the contribution ──────────────────────────────────


def test_scale_floor_propagates_to_canvas_fit_axis() -> None:
    """score() with scale=0.23 and default weight=2_000_000 adds 540_000 to canvas_fit."""
    sg = _make_sg(layout_scale=0.23)
    score, metrics = _score_sg(sg)
    # 0.27 * 2_000_000 = 540_000
    expected_contribution = metrics.scale_below_floor * ScoreWeights().scale_floor_penalty
    # Score must include at least that contribution (canvas_fit ≥ scale contribution)
    assert score >= expected_contribution - 1.0, (
        f"score {score} should be >= {expected_contribution}"
    )


def test_scale_floor_weight_multiplier_respected() -> None:
    """Custom weight=1_000_000 with scale=0.27 → contribution 230_000."""
    weights = ScoreWeights(scale_floor_penalty=1_000_000.0)
    scorer = GeometryScorer(weights=weights, canvas=CanvasTarget())
    sg = _make_sg(layout_scale=0.27)
    score, metrics, _ = scorer.score(sg)
    # metric = 0.5 - 0.27 = 0.23; contribution = 0.23 * 1_000_000 = 230_000
    assert abs(metrics.scale_below_floor - 0.23) < 1e-9
    assert score >= 230_000.0 - 1.0
