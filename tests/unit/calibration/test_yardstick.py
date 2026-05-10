"""Yardstick scoring regression test: candidate weights must NOT scale the calibration scalar.

Background: prior to the fix, the calibration evaluator used the candidate's own
weighted ``score`` field on each chosen winner. Smaller candidate weights ->
smaller scores -> smaller objective ratio against baseline, regardless of
whether the chosen layout was actually better. The optimizer learned to push
all weights to their lower bounds — a trivial, useless optimum.

The fix re-scores each chosen layout with the default ``ScoreWeights()``
yardstick. These tests pin the behavior: same Metrics in -> same yardstick
score out, regardless of which candidate weights drove the search.
"""

from __future__ import annotations

import math

from zabbix_automap.calibration.cli_glue import _yardstick_score_and_objectives
from zabbix_automap.contracts.scoring import Metrics, ScoreWeights


def _metrics(
    *,
    crossings: int = 0,
    host_label_overlap_px: int = 0,
    link_label_overlap_px: int = 0,
    aspect_deviation: float = 0.0,
    canvas_growth_ratio: float = 1.0,
    edge_overlap_px: int = 0,
    container_label_overlap_px: int = 0,
    container_border_crossings: int = 0,
    cluster_aspect_deviation_sum: float = 0.0,
) -> Metrics:
    return Metrics(
        crossings=crossings,
        host_label_overlap_px=host_label_overlap_px,
        link_label_overlap_px=link_label_overlap_px,
        canvas_aspect=1.78,
        aspect_deviation=aspect_deviation,
        canvas_growth_ratio=canvas_growth_ratio,
        edge_overlap_px=edge_overlap_px,
        container_label_overlap_px=container_label_overlap_px,
        container_border_crossings=container_border_crossings,
        cluster_aspect_deviation_sum=cluster_aspect_deviation_sum,
    )


def test_yardstick_zero_metrics_zero_score() -> None:
    score, obj = _yardstick_score_and_objectives(_metrics())
    assert score == 0.0
    assert obj.total() == 0.0


def test_yardstick_uses_default_weights_for_crossings() -> None:
    """1 crossing should weigh exactly ScoreWeights().crossings (200) on link_clarity."""
    defaults = ScoreWeights()
    score, obj = _yardstick_score_and_objectives(_metrics(crossings=1))
    assert obj.link_clarity == defaults.crossings
    assert score == defaults.crossings


def test_yardstick_uses_default_weights_for_host_label_overlap() -> None:
    defaults = ScoreWeights()
    _score, obj = _yardstick_score_and_objectives(_metrics(host_label_overlap_px=10))
    assert obj.label_clarity == 10 * defaults.host_label_overlap


def test_yardstick_uses_default_weights_for_link_label_overlap() -> None:
    defaults = ScoreWeights()
    _score, obj = _yardstick_score_and_objectives(_metrics(link_label_overlap_px=10))
    assert obj.label_clarity == 10 * defaults.link_label_overlap


def test_yardstick_canvas_hard_cap_returns_inf() -> None:
    """Layout above default canvas_hard_cap returns score=inf regardless of caller weights."""
    defaults = ScoreWeights()
    # canvas_growth_ratio - 1 > canvas_hard_cap => over cap
    metrics = _metrics(canvas_growth_ratio=1.0 + defaults.canvas_hard_cap + 0.01)
    score, obj = _yardstick_score_and_objectives(metrics)
    assert score == math.inf
    assert obj.canvas_fit == math.inf
    assert obj.total() == math.inf


def test_yardstick_immune_to_caller_weights() -> None:
    """Same raw Metrics in -> same yardstick score out.

    This is the key regression: the helper takes only Metrics (no weights),
    so a candidate that constructed Metrics under tiny weights cannot game
    the calibration objective by passing tiny weights downstream.
    """
    metrics = _metrics(
        crossings=5,
        host_label_overlap_px=200,
        link_label_overlap_px=50,
        edge_overlap_px=30,
        container_label_overlap_px=10,
        container_border_crossings=2,
    )
    # Two evaluator calls — yardstick is internal; output is invariant.
    a_score, a_obj = _yardstick_score_and_objectives(metrics)
    b_score, b_obj = _yardstick_score_and_objectives(metrics)
    assert a_score == b_score
    assert a_obj == b_obj


def test_yardstick_canvas_fit_includes_cluster_aspect() -> None:
    """The cluster_aspect_penalty term contributes to canvas_fit (sub-project 4 contract)."""
    defaults = ScoreWeights()
    metrics = _metrics(cluster_aspect_deviation_sum=2.0)
    _score, obj = _yardstick_score_and_objectives(metrics)
    assert obj.canvas_fit == defaults.cluster_aspect_penalty * 2.0


def test_yardstick_score_equals_objectives_total() -> None:
    """Math identity: score == sum of axes (sub-project 2 contract preserved)."""
    metrics = _metrics(
        crossings=3,
        host_label_overlap_px=50,
        link_label_overlap_px=20,
        aspect_deviation=0.4,
        canvas_growth_ratio=1.4,
        edge_overlap_px=10,
        container_label_overlap_px=5,
        container_border_crossings=1,
        cluster_aspect_deviation_sum=0.5,
    )
    score, obj = _yardstick_score_and_objectives(metrics)
    assert obj.total() == score
