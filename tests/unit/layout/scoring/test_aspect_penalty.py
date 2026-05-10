"""Tabular cases for aspect penalty: ratio → expected deviation, score."""

from __future__ import annotations

import pytest

from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    ScoreWeights,
    ScoringGeometry,
)
from zabbix_automap.layout.scoring import GeometryScorer


@pytest.mark.parametrize(
    "canvas_w, canvas_h, expected_deviation, expected_score",
    [
        # target=1.778, tolerance=0.3 → no-penalty band [1.478, 2.078]
        (1500, 1000, 0.0, 0.0),  # 1.5 — inside band
        (1778, 1000, 0.0, 0.0),  # 1.778 — exact target
        (2000, 1000, 0.0, 0.0),  # 2.0 — inside band
        (2500, 1000, 0.422, 1688.0),  # 2.5 — 0.422 dev × 4000
        (3500, 1000, 1.422, 5688.0),  # 3.5 — far stretched
        (5000, 1000, 2.922, 11688.0),  # 5.0 — extreme
        (500, 1000, 0.978, 3912.0),  # 0.5 — vertical, also penalised
    ],
)
def test_aspect_penalty_table(
    canvas_w: int,
    canvas_h: int,
    expected_deviation: float,
    expected_score: float,
) -> None:
    canvas = CanvasTarget(width=1920, height=1080, aspect_tolerance=0.3)
    weights = ScoreWeights(
        crossings=0.0,
        host_label_overlap=0.0,
        link_label_overlap=0.0,
        aspect_penalty=4000.0,
        canvas_growth=0.0,
        canvas_growth_budget=10.0,
        canvas_hard_cap=10.0,  # disable canvas penalty
    )
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=canvas_w,
        canvas_height=canvas_h,
    )
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, metrics, _ = scorer.score(sg)
    assert metrics.aspect_deviation == pytest.approx(expected_deviation, abs=0.005)
    assert score == pytest.approx(expected_score, abs=10.0)
