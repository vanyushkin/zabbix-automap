"""M2 unit tests for scoring_correlation module."""

from __future__ import annotations

import pytest

from zabbix_automap.observability.scripts.scoring_correlation import (
    _SAFETY_NETS,
    KnobImpact,
    _correlation_matrix,
    _knob_impact_vectors,
    _pearson,
)
from zabbix_automap.observability.sensitivity import (
    PerturbationResult,
    SensitivityReport,
)

# ── _pearson ──────────────────────────────────────────────────────────────────


def test_pearson_perfect_positive() -> None:
    assert _pearson([1.0, 2.0, 3.0], [2.0, 4.0, 6.0]) == pytest.approx(1.0)


def test_pearson_perfect_negative() -> None:
    assert _pearson([1.0, 2.0, 3.0], [3.0, 2.0, 1.0]) == pytest.approx(-1.0)


def test_pearson_zero_variance() -> None:
    assert _pearson([5.0, 5.0, 5.0], [1.0, 2.0, 3.0]) == 0.0


def test_pearson_too_short() -> None:
    assert _pearson([1.0], [2.0]) == 0.0


def test_pearson_uncorrelated() -> None:
    """Orthogonal signal should produce r close to 0."""
    xs = [1.0, 0.0, -1.0, 0.0]
    ys = [0.0, 1.0, 0.0, -1.0]
    r = _pearson(xs, ys)
    assert abs(r) < 1e-10


# ── _SAFETY_NETS ──────────────────────────────────────────────────────────────


def test_safety_nets_excluded() -> None:
    """G2 + G5 metrics must not appear in correlation analysis."""
    assert "child_overflow_penalty" in _SAFETY_NETS
    assert "host_outside_container_penalty" in _SAFETY_NETS
    assert "scale_floor_penalty" in _SAFETY_NETS


# ── _knob_impact_vectors ──────────────────────────────────────────────────────


def _make_perturbation(knob_name: str, delta: float) -> PerturbationResult:
    return PerturbationResult(
        knob_name=knob_name,
        layer="structure",
        direction="-50%",
        perturbed_value=1.0,
        map_deltas={"map-a": delta},
        winner_changed_per_map={"map-a": False},
    )


def _make_report(perturbations: tuple[PerturbationResult, ...]) -> SensitivityReport:
    return SensitivityReport(
        fixture_name="fixture-a",
        baseline_scores={"map-a": 100_000.0},
        perturbations=perturbations,
    )


def test_knob_impact_vectors_excludes_safety_nets() -> None:
    """Safety-net knobs must not appear in the impact output."""
    reports: dict[str, SensitivityReport] = {
        "fixture-a": _make_report(
            (
                _make_perturbation("child_overflow_penalty", 50_000.0),
                _make_perturbation("aspect_penalty", 10_000.0),
            )
        )
    }
    impacts = _knob_impact_vectors(reports)
    names = {k["knob_name"] for k in impacts}
    assert "child_overflow_penalty" not in names
    assert "host_outside_container_penalty" not in names
    assert "scale_floor_penalty" not in names


def test_knob_impact_vectors_max_abs_delta() -> None:
    """Impact vector value should be the max |Δ| across perturbations for that knob."""
    reports: dict[str, SensitivityReport] = {
        "f": _make_report(
            (
                PerturbationResult(
                    knob_name="aspect_penalty",
                    layer="structure",
                    direction="-50%",
                    perturbed_value=110_000.0,
                    map_deltas={"map-a": 5_000.0, "map-b": -8_000.0},
                    winner_changed_per_map={},
                ),
                PerturbationResult(
                    knob_name="aspect_penalty",
                    layer="structure",
                    direction="+50%",
                    perturbed_value=330_000.0,
                    map_deltas={"map-a": 3_000.0, "map-b": 2_000.0},
                    winner_changed_per_map={},
                ),
            )
        )
    }
    impacts = _knob_impact_vectors(reports)
    aspect = next(k for k in impacts if k["knob_name"] == "aspect_penalty")
    # Max |Δ| across both perturbations: abs(-8000) = 8000
    assert aspect["fixture_deltas"]["f"] == pytest.approx(8_000.0)


def test_knob_impact_vectors_zero_for_missing_knob() -> None:
    """If a knob has no perturbations for a fixture, its impact should be 0."""
    reports: dict[str, SensitivityReport] = {
        "f": _make_report(())  # no perturbations at all
    }
    impacts = _knob_impact_vectors(reports)
    # Every knob should have 0 for "f"
    for k in impacts:
        assert k["fixture_deltas"].get("f", 0.0) == 0.0


# ── _correlation_matrix ───────────────────────────────────────────────────────


def _make_two_knob_impacts(
    knob_a: str,
    knob_b: str,
    deltas_a: list[float],
    deltas_b: list[float],
) -> list[KnobImpact]:
    fixtures = [f"f{i}" for i in range(len(deltas_a))]
    return [
        KnobImpact(knob_name=knob_a, fixture_deltas=dict(zip(fixtures, deltas_a, strict=True))),
        KnobImpact(knob_name=knob_b, fixture_deltas=dict(zip(fixtures, deltas_b, strict=True))),
    ]


def test_correlation_matrix_self_correlation_is_one() -> None:
    """Every knob must have r=1.0 with itself."""
    impacts = _make_two_knob_impacts(
        "aspect_penalty",
        "canvas_growth",
        [1.0, 2.0, 3.0, 4.0],
        [4.0, 3.0, 2.0, 1.0],
    )
    matrix = _correlation_matrix(impacts)
    assert matrix[("aspect_penalty", "aspect_penalty")] == pytest.approx(1.0)
    assert matrix[("canvas_growth", "canvas_growth")] == pytest.approx(1.0)


def test_correlation_matrix_perfect_positive_pair() -> None:
    impacts = _make_two_knob_impacts(
        "crossings",
        "edge_overlap",
        [1.0, 2.0, 3.0, 4.0],
        [2.0, 4.0, 6.0, 8.0],
    )
    matrix = _correlation_matrix(impacts)
    # (crossings, edge_overlap) only stored with i <= j ordering
    key = ("crossings", "edge_overlap")
    assert matrix[key] == pytest.approx(1.0)


def test_correlation_matrix_keys_cover_upper_triangle() -> None:
    """Matrix should contain (a, a), (a, b), (b, b) but NOT both (a,b) and (b,a)."""
    impacts = _make_two_knob_impacts(
        "crossings",
        "edge_overlap",
        [1.0, 2.0, 3.0],
        [3.0, 1.0, 2.0],
    )
    matrix = _correlation_matrix(impacts)
    assert ("crossings", "edge_overlap") in matrix
    # The lower triangle is not populated by _correlation_matrix
    assert ("edge_overlap", "crossings") not in matrix
