"""Unit tests for measure_score."""

from __future__ import annotations

import math

import pytest

from tests.integration.calibration.measure_score import (
    Metrics,
    extract_metrics_from_svg,
    score,
)

_SVG = """<svg width='1000' height='600'>
<g class='selement-label'>
<rect x='100' y='100' width='80' height='40'/>
</g>
<g class='selement-label'>
<rect x='130' y='110' width='80' height='40'/>
</g>
<g class='link'>
<polyline points='0,200 500,200 500,300'/>
</g>
<g class='link'>
<polyline points='0,250 1000,250'/>
</g>
</svg>"""


def test_extract_metrics_canvas_area() -> None:
    m = extract_metrics_from_svg(_SVG)
    assert m.canvas_area == 1000 * 600


def test_extract_metrics_overlap_area_nonzero() -> None:
    """Two labels overlap on a 50x30 region."""
    m = extract_metrics_from_svg(_SVG)
    assert m.overlap_pixel_area == 50 * 30


def test_extract_metrics_crossing_count() -> None:
    """Two polylines cross once at (500, 250)."""
    m = extract_metrics_from_svg(_SVG)
    assert m.crossing_count == 1


def test_extract_metrics_crossings_from_zabbix_line_elements() -> None:
    """Zabbix sysmap emits each link as <line x1 y1 x2 y2>; harness
    must count crossings between line elements (not just polylines).
    """
    svg_zabbix = """<svg width='1000' height='600'>
    <g class='map-links'>
    <line x1='0' y1='200' x2='1000' y2='200'/>
    <line x1='500' y1='0' x2='500' y2='600'/>
    </g>
    </svg>"""
    m = extract_metrics_from_svg(svg_zabbix)
    assert m.crossing_count == 1, "horizontal + vertical line must cross at (500, 200)"


def test_score_zero_when_metrics_match_baseline() -> None:
    baseline = Metrics(canvas_area=1_000_000, overlap_pixel_area=0, crossing_count=0)
    assert score(baseline, baseline=baseline) == 0


def test_score_growth_within_budget_no_canvas_penalty() -> None:
    baseline = Metrics(canvas_area=1_000_000, overlap_pixel_area=0, crossing_count=0)
    proposed = Metrics(canvas_area=1_300_000, overlap_pixel_area=0, crossing_count=0)
    # 30% growth == budget → no penalty (allow float rounding)
    assert score(proposed, baseline=baseline) == pytest.approx(0.0, abs=1e-9)


def test_score_canvas_growth_above_budget_penalized() -> None:
    baseline = Metrics(canvas_area=1_000_000, overlap_pixel_area=0, crossing_count=0)
    proposed = Metrics(canvas_area=1_500_000, overlap_pixel_area=0, crossing_count=0)
    # 50% growth, budget 30% → penalty on 20% = 0.20 * 5000 = 1000
    assert score(proposed, baseline=baseline) == pytest.approx(1000.0)


def test_score_one_crossing_outweighs_full_canvas_budget() -> None:
    baseline = Metrics(canvas_area=1_000_000, overlap_pixel_area=0, crossing_count=0)
    proposed_a = Metrics(canvas_area=1_000_000, overlap_pixel_area=0, crossing_count=1)
    proposed_b = Metrics(canvas_area=1_300_000, overlap_pixel_area=0, crossing_count=0)
    assert score(proposed_a, baseline=baseline) > score(proposed_b, baseline=baseline)


def test_score_hard_cap_returns_inf() -> None:
    baseline = Metrics(canvas_area=1_000_000, overlap_pixel_area=0, crossing_count=0)
    # 100 % growth → exceeds 60 % hard cap
    proposed = Metrics(canvas_area=2_000_000, overlap_pixel_area=0, crossing_count=0)
    assert score(proposed, baseline=baseline) == math.inf


def test_score_overlap_per_pixel_weight_one() -> None:
    baseline = Metrics(canvas_area=1_000_000, overlap_pixel_area=0, crossing_count=0)
    proposed = Metrics(canvas_area=1_000_000, overlap_pixel_area=42, crossing_count=0)
    assert score(proposed, baseline=baseline) == pytest.approx(42.0)


def test_score_zero_baseline_canvas_does_not_divide_by_zero() -> None:
    """Defensive: empty baseline should not raise.

    Score = 2 crossings × W_CROSS (200, lowered in F-16) = 400.
    """
    baseline = Metrics(canvas_area=0, overlap_pixel_area=0, crossing_count=0)
    proposed = Metrics(canvas_area=1_000_000, overlap_pixel_area=0, crossing_count=2)
    assert score(proposed, baseline=baseline) == pytest.approx(400.0)


def test_extract_no_labels_no_overlap() -> None:
    svg = "<svg width='800' height='600'></svg>"
    m = extract_metrics_from_svg(svg)
    assert m.overlap_pixel_area == 0
    assert m.crossing_count == 0
    assert m.canvas_area == 800 * 600


def test_extract_polyline_with_invalid_token_skips() -> None:
    """Malformed point tokens shouldn't crash extraction."""
    svg = "<svg width='100' height='100'><polyline points='0,0 abc,def 10,10'/></svg>"
    m = extract_metrics_from_svg(svg)
    # Only 2 valid points → polyline preserved with 2 points → no crossings
    assert m.crossing_count == 0
