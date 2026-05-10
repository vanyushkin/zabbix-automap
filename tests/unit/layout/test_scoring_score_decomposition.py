"""Characterisation test for ``GeometryScorer.score()`` — pins structural behavior
across the T6 refactor.

Asserts identity (``objectives.total() == score``), sign (axes ≥ 0), and
finiteness across the over-cap / normal paths. Does NOT lock specific numeric
values — that responsibility belongs to ``tests/unit/layout/scoring/test_geometry_scorer.py``.
"""

from __future__ import annotations

import math

from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    ScoreWeights,
    ScoringGeometry,
)
from zabbix_automap.layout.scoring import GeometryScorer


def _build_minimal_geometry(*, growth_ratio: float) -> ScoringGeometry:
    """Construct the smallest valid ScoringGeometry that triggers the desired growth_ratio.

    To get growth_ratio = R against target 1920×1080 (area 2_073_600):
      candidate_area = R × 2_073_600
    Choose canvas_width=1920, candidate canvas_height = round(growth_ratio × 1080).
    All other metrics are zero: no polylines, no labels, no containers, no icons.
    layout_scale=1.0 keeps scale_below_floor=0.
    """
    width = 1920
    height = round(growth_ratio * 1080)
    return ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=width,
        canvas_height=height,
        container_rects=(),
        aspect_qualifying_container_rects=(),
        parent_children_rects=(),
        layout_scale=1.0,
    )


def test_normal_path_score_decomposition_is_locked() -> None:
    sg = _build_minimal_geometry(growth_ratio=1.10)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=CanvasTarget(width=1920, height=1080))

    score, metrics, objectives = scorer.score(sg)

    assert math.isfinite(score)
    assert metrics.over_hard_cap is False
    assert math.isclose(objectives.total(), score)
    # Identity-style pins (do NOT lock specific values — that would
    # require recomputing all 16 metric fields by hand; the identity is
    # what the refactor must preserve).
    assert objectives.canvas_fit >= 0
    assert objectives.link_clarity >= 0
    assert objectives.label_clarity >= 0
    assert objectives.container_respect >= 0


def test_overcap_path_returns_infinite_score_with_identity_preserved() -> None:
    weights = ScoreWeights()
    # Build a geometry whose growth_ratio exceeds 1.0 + canvas_hard_cap.
    sg = _build_minimal_geometry(growth_ratio=1.0 + weights.canvas_hard_cap + 0.1)
    scorer = GeometryScorer(weights=weights, canvas=CanvasTarget(width=1920, height=1080))

    score, metrics, objectives = scorer.score(sg)

    assert math.isinf(score)
    assert metrics.over_hard_cap is True
    assert math.isinf(objectives.canvas_fit)
    assert math.isfinite(objectives.link_clarity)
    assert math.isfinite(objectives.label_clarity)
    assert math.isfinite(objectives.container_respect)
    # Identity must hold even when score is infinite:
    assert objectives.total() == score
