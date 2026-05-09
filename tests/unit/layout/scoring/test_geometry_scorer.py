"""GeometryScorer: crossings and aggregate score."""

from __future__ import annotations

from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    ScoreWeights,
    ScoringGeometry,
)
from zabbix_automap.layout.scoring import GeometryScorer


def _empty_baseline() -> ScoringGeometry:
    return ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=1000,
        canvas_height=1000,
    )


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
    score, metrics = scorer.score(sg, baseline=_empty_baseline())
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
    score, metrics = scorer.score(sg, baseline=_empty_baseline())
    assert metrics.crossings == 1
    assert score == 1000.0
