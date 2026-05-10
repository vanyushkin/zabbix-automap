"""Unit tests for observability/doctor.py.

Each heuristic is exercised with both a triggering condition and a
within-tolerance condition to verify the guard logic.  Helpers build
synthetic MapExplain / FixtureExplain objects cheaply (no pipeline run).
"""

from __future__ import annotations

import json

from zabbix_automap.contracts.scoring import ScoreWeights
from zabbix_automap.observability.doctor import (
    Diagnosis,
    diagnose,
    format_doctor_json,
    format_doctor_text,
)
from zabbix_automap.observability.explain import (
    AxisBreakdown,
    FixtureExplain,
    MapExplain,
    TermContribution,
)

# ── Helpers ───────────────────────────────────────────────────────────────────


def _term(name: str, raw: float, weight: float) -> TermContribution:
    return TermContribution(
        term_name=name,
        raw_metric=raw,
        weight=weight,
        contribution=raw * weight,
    )


def _axis(name: str, terms: tuple[TermContribution, ...], score: float) -> AxisBreakdown:
    total = sum(t.contribution for t in terms)
    pct = round(total / score * 100.0, 1) if score else 0.0
    return AxisBreakdown(axis_name=name, total=total, pct_of_score=pct, terms=terms)


def _make_map(
    *,
    map_name: str = "test-map",
    aspect_deviation: float = 0.1,
    canvas_aspect_actual: float = 1.78,
    canvas_aspect_target: float = 1.78,
    winner_score: float = 10000.0,
    score_axes: tuple[AxisBreakdown, ...] | None = None,
    pareto_size: int = 3,
) -> MapExplain:
    """Build a synthetic MapExplain for heuristic testing.

    The default axes are deliberately balanced: each axis contributes ~25% of
    the total score, so no single axis triggers the dominant-axis heuristic
    (> 70%) unless the caller explicitly sets up that condition.  The
    ``crossings`` baseline (500 × 50 = 25 000) anchors the total well above
    small aspect_deviation contributions, keeping canvas_fit below 70%.
    """
    if score_axes is None:
        # Baseline crossings term ensures link_clarity is a significant share,
        # preventing canvas_fit from dominating on small aspect_deviation values.
        _CROSSINGS_BASELINE = 500  # 500 × weight 50 = 25 000
        link_terms: tuple[TermContribution, ...] = (
            _term("crossings", float(_CROSSINGS_BASELINE), 50.0),
            _term("edge_overlap", 0.0, 156.0),
        )
        label_terms: tuple[TermContribution, ...] = (
            _term("host_label_overlap", 0.0, 0.5),
            _term("link_label_overlap", 0.0, 20.0),
            _term("icon_label_overlap", 0.0, 1.0),
            _term("container_label_overlap", 0.0, 4.3),
        )
        container_terms: tuple[TermContribution, ...] = (
            _term("container_border_cross", 0.0, 294.0),
        )
        canvas_terms: tuple[TermContribution, ...] = (
            _term("aspect_penalty", aspect_deviation, 220000.0),
            _term("canvas_growth", 0.0, 1000.0),
            _term("cluster_aspect_penalty", 0.0, 990.0),
            _term("parent_fill_penalty", 0.0, 10.0),
        )
        # Recalculate winner_score to match terms (avoids mismatches)
        computed_score = (
            sum(t.contribution for t in link_terms)
            + sum(t.contribution for t in label_terms)
            + sum(t.contribution for t in container_terms)
            + sum(t.contribution for t in canvas_terms)
        )
        effective_score = computed_score if computed_score > 0.0 else winner_score

        def _mk_axis(name: str, terms: tuple[TermContribution, ...]) -> AxisBreakdown:
            total = sum(t.contribution for t in terms)
            pct = round(total / effective_score * 100.0, 1) if effective_score else 0.0
            return AxisBreakdown(axis_name=name, total=total, pct_of_score=pct, terms=terms)

        score_axes = (
            _mk_axis("link_clarity", link_terms),
            _mk_axis("label_clarity", label_terms),
            _mk_axis("container_respect", container_terms),
            _mk_axis("canvas_fit", canvas_terms),
        )
        winner_score = effective_score

    return MapExplain(
        map_name=map_name,
        canvas_width=1920,
        canvas_height=1080,
        canvas_aspect_target=canvas_aspect_target,
        canvas_aspect_actual=canvas_aspect_actual,
        aspect_deviation=aspect_deviation,
        winner_score=winner_score,
        score_axes=score_axes,
        alt_candidates=(),
        pareto_size=pareto_size,
    )


def _make_fixture(maps: tuple[MapExplain, ...], fixture_name: str = "test") -> FixtureExplain:
    return FixtureExplain(
        fixture_name=fixture_name,
        weights=ScoreWeights(),
        maps=maps,
        enrichment_summary="synthetic",
        rule_trace_summary="synthetic",
    )


# ── aspect heuristic ──────────────────────────────────────────────────────────


def test_aspect_diagnosis_fires_error_on_high_deviation() -> None:
    m = _make_map(aspect_deviation=0.6, canvas_aspect_actual=2.5, canvas_aspect_target=1.78)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    aspect_diag = [d for d in diagnoses if d.suggested_knob == "aspect_penalty"]
    assert len(aspect_diag) >= 1
    assert aspect_diag[0].severity == "error"
    assert "0.60" in aspect_diag[0].summary


def test_aspect_diagnosis_fires_warning_on_borderline_deviation() -> None:
    m = _make_map(aspect_deviation=0.4, canvas_aspect_actual=2.2, canvas_aspect_target=1.78)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    aspect_diag = [d for d in diagnoses if d.suggested_knob == "aspect_penalty"]
    assert len(aspect_diag) >= 1
    assert aspect_diag[0].severity == "warning"


def test_aspect_diagnosis_silent_within_tolerance() -> None:
    """aspect_deviation=0.1 should NOT trigger the aspect heuristic.

    The dominant-axis heuristic may still fire for a different reason; we
    specifically check that _diagnose_aspect (summary contains
    "aspect_deviation=") does not emit a diagnosis.
    """
    m = _make_map(aspect_deviation=0.1)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    # Filter to only diagnoses from the aspect heuristic (not dominant-axis)
    aspect_specific = [d for d in diagnoses if "aspect_deviation=" in d.summary]
    assert not aspect_specific


def test_aspect_diagnosis_exactly_at_warn_threshold_is_silent() -> None:
    """Exactly at 0.3 should NOT trigger the aspect heuristic (> not >=).

    Same caveat as above: we filter to aspect-heuristic diagnoses only.
    """
    m = _make_map(aspect_deviation=0.3)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    aspect_specific = [d for d in diagnoses if "aspect_deviation=" in d.summary]
    assert not aspect_specific


# ── dominant axis heuristic ───────────────────────────────────────────────────


def _make_map_with_dominant_axis(dominant_pct: float) -> MapExplain:
    """Return a MapExplain whose canvas_fit axis has the given pct_of_score."""
    total_score = 10000.0
    dominant_total = dominant_pct / 100.0 * total_score
    rest = total_score - dominant_total

    # Build a single large term for canvas_fit
    canvas_terms: tuple[TermContribution, ...] = (
        _term("aspect_penalty", dominant_total / 220000.0, 220000.0),
        _term("canvas_growth", 0.0, 1000.0),
        _term("cluster_aspect_penalty", 0.0, 990.0),
        _term("parent_fill_penalty", 0.0, 10.0),
    )
    # Adjust to hit exact pct
    canvas_terms = (
        TermContribution(
            term_name="aspect_penalty",
            raw_metric=dominant_total,
            weight=1.0,
            contribution=dominant_total,
        ),
        _term("canvas_growth", 0.0, 1000.0),
        _term("cluster_aspect_penalty", 0.0, 990.0),
        _term("parent_fill_penalty", 0.0, 10.0),
    )

    link_terms: tuple[TermContribution, ...] = (
        TermContribution(
            term_name="crossings",
            raw_metric=rest,
            weight=1.0,
            contribution=rest,
        ),
        _term("edge_overlap", 0.0, 156.0),
    )
    label_terms: tuple[TermContribution, ...] = (
        _term("host_label_overlap", 0.0, 0.5),
        _term("link_label_overlap", 0.0, 20.0),
        _term("icon_label_overlap", 0.0, 1.0),
        _term("container_label_overlap", 0.0, 4.3),
    )
    container_terms: tuple[TermContribution, ...] = (_term("container_border_cross", 0.0, 294.0),)

    axes = (
        AxisBreakdown(
            axis_name="link_clarity",
            total=rest,
            pct_of_score=round(rest / total_score * 100.0, 1),
            terms=link_terms,
        ),
        AxisBreakdown(
            axis_name="label_clarity",
            total=0.0,
            pct_of_score=0.0,
            terms=label_terms,
        ),
        AxisBreakdown(
            axis_name="container_respect",
            total=0.0,
            pct_of_score=0.0,
            terms=container_terms,
        ),
        AxisBreakdown(
            axis_name="canvas_fit",
            total=dominant_total,
            pct_of_score=round(dominant_pct, 1),
            terms=canvas_terms,
        ),
    )
    return MapExplain(
        map_name="test-dominant",
        canvas_width=1920,
        canvas_height=1080,
        canvas_aspect_target=1.78,
        canvas_aspect_actual=1.78,
        aspect_deviation=0.0,
        winner_score=total_score,
        score_axes=axes,
        alt_candidates=(),
        pareto_size=3,
    )


def test_dominant_axis_fires_when_single_axis_exceeds_threshold() -> None:
    m = _make_map_with_dominant_axis(80.0)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    dominant_diag = [d for d in diagnoses if "dominates" in d.summary]
    assert len(dominant_diag) >= 1
    assert dominant_diag[0].severity == "warning"
    assert "canvas_fit" in dominant_diag[0].summary


def test_dominant_axis_finds_biggest_term() -> None:
    m = _make_map_with_dominant_axis(80.0)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    dominant_diag = [d for d in diagnoses if "dominates" in d.summary]
    assert dominant_diag
    # The biggest term in canvas_fit is aspect_penalty (contribution = 8000)
    assert dominant_diag[0].suggested_knob == "aspect_penalty"


def test_dominant_axis_silent_below_threshold() -> None:
    m = _make_map_with_dominant_axis(50.0)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    assert not any("dominates" in d.summary for d in diagnoses)


def test_dominant_axis_exactly_at_threshold_is_silent() -> None:
    """Exactly 70.0% should NOT trigger (> not >=)."""
    m = _make_map_with_dominant_axis(70.0)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    assert not any("dominates" in d.summary for d in diagnoses)


# ── label collision heuristic ─────────────────────────────────────────────────


def _map_with_label_overlaps(
    host_overlap_px: float = 0.0,
    link_overlap_px: float = 0.0,
) -> MapExplain:
    """Build a MapExplain with controlled label-overlap values.

    A crossings baseline (500 × 50 = 25 000) ensures the link_clarity
    axis contributes a significant slice of the total score, so even
    large label overlaps stay below the 70% dominant-axis threshold.
    This prevents spurious dominant-axis diagnoses from contaminating
    the label-overlap heuristic tests.
    """
    link_terms: tuple[TermContribution, ...] = (
        _term("crossings", 500.0, 50.0),  # 25 000 baseline
        _term("edge_overlap", 0.0, 156.0),
    )
    link_total = sum(t.contribution for t in link_terms)
    label_terms: tuple[TermContribution, ...] = (
        _term("host_label_overlap", host_overlap_px, 0.5),
        _term("link_label_overlap", link_overlap_px, 20.0),
        _term("icon_label_overlap", 0.0, 1.0),
        _term("container_label_overlap", 0.0, 4.3),
    )
    label_total = sum(t.contribution for t in label_terms)
    canvas_terms: tuple[TermContribution, ...] = (
        _term("aspect_penalty", 0.0, 220000.0),
        _term("canvas_growth", 0.0, 1000.0),
        _term("cluster_aspect_penalty", 0.0, 990.0),
        _term("parent_fill_penalty", 0.0, 10.0),
    )
    container_terms: tuple[TermContribution, ...] = (_term("container_border_cross", 0.0, 294.0),)
    rest_total = sum(t.contribution for t in canvas_terms + container_terms)
    total_score = link_total + label_total + rest_total
    if total_score == 0.0:
        total_score = 1.0

    def _pct(v: float) -> float:
        return round(v / total_score * 100.0, 1)

    axes = (
        AxisBreakdown(
            axis_name="link_clarity",
            total=link_total,
            pct_of_score=_pct(link_total),
            terms=link_terms,
        ),
        AxisBreakdown(
            axis_name="label_clarity",
            total=label_total,
            pct_of_score=_pct(label_total),
            terms=label_terms,
        ),
        AxisBreakdown(
            axis_name="container_respect",
            total=0.0,
            pct_of_score=0.0,
            terms=container_terms,
        ),
        AxisBreakdown(
            axis_name="canvas_fit",
            total=0.0,
            pct_of_score=0.0,
            terms=canvas_terms,
        ),
    )
    return MapExplain(
        map_name="label-test",
        canvas_width=1920,
        canvas_height=1080,
        canvas_aspect_target=1.78,
        canvas_aspect_actual=1.78,
        aspect_deviation=0.0,
        winner_score=total_score,
        score_axes=axes,
        alt_candidates=(),
        pareto_size=3,
    )


def test_host_label_overlap_fires_above_threshold() -> None:
    m = _map_with_label_overlaps(host_overlap_px=6000.0)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    host_diag = [d for d in diagnoses if d.suggested_knob == "host_label_overlap"]
    assert len(host_diag) >= 1
    assert host_diag[0].severity == "warning"
    assert "6000" in host_diag[0].summary


def test_host_label_overlap_silent_below_threshold() -> None:
    m = _map_with_label_overlaps(host_overlap_px=3000.0)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    assert not any(d.suggested_knob == "host_label_overlap" for d in diagnoses)


def test_link_label_overlap_fires_above_threshold() -> None:
    m = _map_with_label_overlaps(link_overlap_px=2000.0)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    link_diag = [d for d in diagnoses if d.suggested_knob == "link_label_overlap"]
    assert len(link_diag) >= 1
    assert link_diag[0].severity == "warning"
    assert "2000" in link_diag[0].summary


def test_link_label_overlap_silent_below_threshold() -> None:
    m = _map_with_label_overlaps(link_overlap_px=500.0)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    assert not any(d.suggested_knob == "link_label_overlap" for d in diagnoses)


# ── canvas growth heuristic ───────────────────────────────────────────────────


def _map_with_canvas_growth(growth_over_budget: float) -> MapExplain:
    """Build a MapExplain with a controlled canvas_growth raw_metric.

    A crossings baseline keeps link_clarity below 70%, preventing the
    dominant-axis heuristic from firing on canvas_fit unexpectedly.
    """
    # link baseline: 500 crossings × weight 50 = 25 000
    link_terms: tuple[TermContribution, ...] = (
        _term("crossings", 500.0, 50.0),
        _term("edge_overlap", 0.0, 156.0),
    )
    link_total = sum(t.contribution for t in link_terms)

    canvas_growth_contribution = growth_over_budget * 1000.0  # weight=1000
    canvas_terms: tuple[TermContribution, ...] = (
        _term("aspect_penalty", 0.0, 220000.0),
        TermContribution(
            term_name="canvas_growth",
            raw_metric=growth_over_budget,
            weight=1000.0,
            contribution=canvas_growth_contribution,
        ),
        _term("cluster_aspect_penalty", 0.0, 990.0),
        _term("parent_fill_penalty", 0.0, 10.0),
    )
    canvas_total = sum(t.contribution for t in canvas_terms)
    total_score = link_total + canvas_total
    if total_score == 0.0:
        total_score = 1.0

    def _pct(v: float) -> float:
        return round(v / total_score * 100.0, 1)

    axes = (
        AxisBreakdown(
            axis_name="link_clarity",
            total=link_total,
            pct_of_score=_pct(link_total),
            terms=link_terms,
        ),
        AxisBreakdown(
            axis_name="label_clarity",
            total=0.0,
            pct_of_score=0.0,
            terms=(
                _term("host_label_overlap", 0.0, 0.5),
                _term("link_label_overlap", 0.0, 20.0),
                _term("icon_label_overlap", 0.0, 1.0),
                _term("container_label_overlap", 0.0, 4.3),
            ),
        ),
        AxisBreakdown(
            axis_name="container_respect",
            total=0.0,
            pct_of_score=0.0,
            terms=(_term("container_border_cross", 0.0, 294.0),),
        ),
        AxisBreakdown(
            axis_name="canvas_fit",
            total=canvas_total,
            pct_of_score=_pct(canvas_total),
            terms=canvas_terms,
        ),
    )
    return MapExplain(
        map_name="growth-test",
        canvas_width=2400,
        canvas_height=1200,
        canvas_aspect_target=1.78,
        canvas_aspect_actual=2.0,
        aspect_deviation=0.0,
        winner_score=total_score,
        score_axes=axes,
        alt_candidates=(),
        pareto_size=3,
    )


def test_canvas_growth_fires_above_threshold() -> None:
    m = _map_with_canvas_growth(0.7)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    growth_diag = [d for d in diagnoses if d.suggested_knob == "canvas_growth"]
    assert len(growth_diag) >= 1
    assert growth_diag[0].severity == "warning"
    assert "70%" in growth_diag[0].summary


def test_canvas_growth_silent_below_threshold() -> None:
    m = _map_with_canvas_growth(0.3)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    assert not any(d.suggested_knob == "canvas_growth" for d in diagnoses)


def test_canvas_growth_exactly_at_threshold_fires() -> None:
    """Exactly at threshold 0.5 should trigger (condition is raw_metric < threshold → silent).

    The check in _diagnose_canvas_growth is ``raw_metric < _CANVAS_GROWTH_THRESHOLD``,
    so values >= 0.5 fire.  This test documents that the boundary is inclusive.
    """
    m = _map_with_canvas_growth(0.5)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    assert any(d.suggested_knob == "canvas_growth" for d in diagnoses)


# ── pareto health heuristic ───────────────────────────────────────────────────


def test_pareto_fires_when_collapsed_to_one() -> None:
    m = _make_map(pareto_size=1)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    pareto_diag = [d for d in diagnoses if "Pareto" in d.summary]
    assert len(pareto_diag) >= 1
    assert pareto_diag[0].severity == "warning"
    assert "1" in pareto_diag[0].summary


def test_pareto_silent_when_healthy() -> None:
    m = _make_map(pareto_size=4)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    assert not any("Pareto" in d.summary for d in diagnoses)


# ── formatters ────────────────────────────────────────────────────────────────


def test_format_doctor_text_all_clear() -> None:
    assert format_doctor_text(()) == "✓ All clear: no warnings."


def test_format_doctor_text_with_warning() -> None:
    d = Diagnosis(
        severity="warning",
        map_name="my-map",
        summary="X happened",
        suggested_knob="aspect_penalty",
        suggested_action="bump 1.5x",
    )
    out = format_doctor_text((d,))
    assert "my-map" in out
    assert "X happened" in out
    assert "aspect_penalty" in out
    assert "bump 1.5x" in out
    assert "⚠" in out


def test_format_doctor_text_with_error() -> None:
    d = Diagnosis(
        severity="error",
        map_name="broken-map",
        summary="Very bad",
        suggested_knob=None,
        suggested_action="investigate manually",
    )
    out = format_doctor_text((d,))
    assert "✗" in out
    assert "broken-map" in out
    assert "investigate manually" in out
    assert "knob" not in out


def test_format_doctor_text_info_icon() -> None:
    d = Diagnosis(
        severity="info",
        map_name="info-map",
        summary="Just info",
        suggested_knob=None,
        suggested_action=None,
    )
    out = format_doctor_text((d,))
    assert "ℹ" in out


def test_format_doctor_json_is_valid() -> None:
    d = Diagnosis(
        severity="warning",
        map_name="test",
        summary="Something",
        suggested_knob="crossings",
        suggested_action="bump 2x",
    )
    raw = format_doctor_json((d,))
    data = json.loads(raw)
    assert isinstance(data, list)
    assert len(data) == 1
    item = data[0]
    assert item["severity"] == "warning"
    assert item["map_name"] == "test"
    assert item["summary"] == "Something"
    assert item["suggested_knob"] == "crossings"
    assert item["suggested_action"] == "bump 2x"


def test_format_doctor_json_empty() -> None:
    raw = format_doctor_json(())
    data = json.loads(raw)
    assert data == []


# ── multiple maps ─────────────────────────────────────────────────────────────


def test_diagnose_covers_all_maps() -> None:
    """Diagnoses should be emitted for every map in the fixture."""
    m1 = _make_map(map_name="map-a", pareto_size=1)  # triggers pareto warning
    m2 = _make_map(map_name="map-b", pareto_size=1)  # triggers pareto warning
    fe = _make_fixture((m1, m2))
    diagnoses = diagnose(fe)
    map_names = {d.map_name for d in diagnoses}
    assert "map-a" in map_names
    assert "map-b" in map_names


def test_diagnose_empty_maps() -> None:
    """FixtureExplain with no maps must return an empty tuple."""
    fe = _make_fixture(())
    diagnoses = diagnose(fe)
    assert diagnoses == ()


# ── overflow heuristic (G2) ───────────────────────────────────────────────────


def _map_with_overflow(
    child_overflow_area: float = 0.0,
    host_outside_count: float = 0.0,
) -> MapExplain:
    """Build a MapExplain with controlled G2 overflow raw metrics.

    A crossings baseline (500 × 50 = 25 000) keeps link_clarity non-trivial
    so no single axis accidentally exceeds 70% and triggers the dominant-axis
    heuristic unexpectedly.
    """
    link_terms: tuple[TermContribution, ...] = (
        _term("crossings", 500.0, 50.0),
        _term("edge_overlap", 0.0, 156.0),
    )
    link_total = sum(t.contribution for t in link_terms)
    label_terms: tuple[TermContribution, ...] = (
        _term("host_label_overlap", 0.0, 0.5),
        _term("link_label_overlap", 0.0, 20.0),
        _term("icon_label_overlap", 0.0, 1.0),
        _term("container_label_overlap", 0.0, 4.3),
    )
    container_terms: tuple[TermContribution, ...] = (
        _term("container_border_cross", 0.0, 294.0),
        _term("child_overflow_penalty", child_overflow_area, 100.0),
        _term("host_outside_container_penalty", host_outside_count, 50000.0),
    )
    canvas_terms: tuple[TermContribution, ...] = (
        _term("aspect_penalty", 0.0, 220000.0),
        _term("canvas_growth", 0.0, 1000.0),
        _term("cluster_aspect_penalty", 0.0, 990.0),
        _term("parent_fill_penalty", 0.0, 10.0),
    )
    container_total = sum(t.contribution for t in container_terms)
    rest_total = sum(t.contribution for t in label_terms + canvas_terms)
    total_score = link_total + rest_total + container_total
    if total_score == 0.0:
        total_score = 1.0

    def _pct(v: float) -> float:
        return round(v / total_score * 100.0, 1)

    axes = (
        AxisBreakdown(
            axis_name="link_clarity",
            total=link_total,
            pct_of_score=_pct(link_total),
            terms=link_terms,
        ),
        AxisBreakdown(
            axis_name="label_clarity",
            total=0.0,
            pct_of_score=0.0,
            terms=label_terms,
        ),
        AxisBreakdown(
            axis_name="container_respect",
            total=container_total,
            pct_of_score=_pct(container_total),
            terms=container_terms,
        ),
        AxisBreakdown(
            axis_name="canvas_fit",
            total=0.0,
            pct_of_score=0.0,
            terms=canvas_terms,
        ),
    )
    return MapExplain(
        map_name="overflow-test",
        canvas_width=1920,
        canvas_height=1080,
        canvas_aspect_target=1.78,
        canvas_aspect_actual=1.78,
        aspect_deviation=0.0,
        winner_score=total_score,
        score_axes=axes,
        alt_candidates=(),
        pareto_size=3,
    )


def test_overflow_child_overflow_fires_when_area_nonzero() -> None:
    m = _map_with_overflow(child_overflow_area=5000.0)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    # _diagnose_overflow always fires ERROR; _diagnose_dominant_axis may also fire WARNING.
    # We care that the ERROR diagnosis is present.
    error_diag = [
        d
        for d in diagnoses
        if d.suggested_knob == "child_overflow_penalty" and d.severity == "error"
    ]
    assert len(error_diag) >= 1
    assert "5000" in error_diag[0].summary


def test_overflow_child_overflow_silent_when_zero() -> None:
    m = _map_with_overflow(child_overflow_area=0.0)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    # No error-severity diagnoses for child_overflow_penalty
    error_diag = [
        d
        for d in diagnoses
        if d.suggested_knob == "child_overflow_penalty" and d.severity == "error"
    ]
    assert not error_diag


def test_overflow_host_outside_fires_when_count_nonzero() -> None:
    m = _map_with_overflow(host_outside_count=6.0)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    # _diagnose_overflow fires ERROR; _diagnose_dominant_axis may fire WARNING for the same knob.
    # We specifically look for the ERROR severity entry.
    error_diag = [
        d
        for d in diagnoses
        if d.suggested_knob == "host_outside_container_penalty" and d.severity == "error"
    ]
    assert len(error_diag) >= 1
    assert "6" in error_diag[0].summary


def test_overflow_host_outside_silent_when_zero() -> None:
    m = _map_with_overflow(host_outside_count=0.0)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    error_diag = [
        d
        for d in diagnoses
        if d.suggested_knob == "host_outside_container_penalty" and d.severity == "error"
    ]
    assert not error_diag


def test_overflow_both_fire_independently() -> None:
    """Both overflow heuristics fire when both metrics are non-zero."""
    m = _map_with_overflow(child_overflow_area=1000.0, host_outside_count=3.0)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    knobs_fired = {d.suggested_knob for d in diagnoses}
    assert "child_overflow_penalty" in knobs_fired
    assert "host_outside_container_penalty" in knobs_fired


# ── scale_floor heuristic (G5) ────────────────────────────────────────────────


def _map_with_scale_floor(scale_below_floor: float = 0.0) -> MapExplain:
    """Build a MapExplain with a controlled scale_floor_penalty raw metric.

    A crossings baseline (500 × 50 = 25 000) keeps link_clarity non-trivial
    so the dominant-axis heuristic does not fire unexpectedly.
    """
    link_terms: tuple[TermContribution, ...] = (
        _term("crossings", 500.0, 50.0),
        _term("edge_overlap", 0.0, 156.0),
    )
    link_total = sum(t.contribution for t in link_terms)
    label_terms: tuple[TermContribution, ...] = (
        _term("host_label_overlap", 0.0, 0.5),
        _term("link_label_overlap", 0.0, 20.0),
        _term("icon_label_overlap", 0.0, 1.0),
        _term("container_label_overlap", 0.0, 4.3),
    )
    container_terms: tuple[TermContribution, ...] = (_term("container_border_cross", 0.0, 294.0),)
    canvas_terms: tuple[TermContribution, ...] = (
        _term("aspect_penalty", 0.0, 220000.0),
        _term("canvas_growth", 0.0, 1000.0),
        _term("cluster_aspect_penalty", 0.0, 990.0),
        _term("parent_fill_penalty", 0.0, 10.0),
        _term("scale_floor_penalty", scale_below_floor, 2_000_000.0),
    )
    canvas_total = sum(t.contribution for t in canvas_terms)
    total_score = link_total + canvas_total
    if total_score == 0.0:
        total_score = 1.0

    def _pct(v: float) -> float:
        return round(v / total_score * 100.0, 1)

    axes = (
        AxisBreakdown(
            axis_name="link_clarity",
            total=link_total,
            pct_of_score=_pct(link_total),
            terms=link_terms,
        ),
        AxisBreakdown(
            axis_name="label_clarity",
            total=0.0,
            pct_of_score=0.0,
            terms=label_terms,
        ),
        AxisBreakdown(
            axis_name="container_respect",
            total=0.0,
            pct_of_score=0.0,
            terms=container_terms,
        ),
        AxisBreakdown(
            axis_name="canvas_fit",
            total=canvas_total,
            pct_of_score=_pct(canvas_total),
            terms=canvas_terms,
        ),
    )
    return MapExplain(
        map_name="scale-floor-test",
        canvas_width=1920,
        canvas_height=1080,
        canvas_aspect_target=1.78,
        canvas_aspect_actual=1.78,
        aspect_deviation=0.0,
        winner_score=total_score,
        score_axes=axes,
        alt_candidates=(),
        pareto_size=3,
    )


def test_scale_floor_fires_error_when_scale_below_half() -> None:
    """scale=0.23 → scale_below_floor=0.27 → error diagnosis fires."""
    m = _map_with_scale_floor(scale_below_floor=0.27)  # 0.5 - 0.23
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    floor_diag = [d for d in diagnoses if d.suggested_knob == "scale_floor_penalty"]
    assert len(floor_diag) >= 1
    error_diag = [d for d in floor_diag if d.severity == "error"]
    assert len(error_diag) >= 1, "expected ERROR severity for scale < 0.5"
    assert "0.23" in error_diag[0].summary
    assert "below 0.5 floor" in error_diag[0].summary


def test_scale_floor_silent_when_scale_at_or_above_half() -> None:
    """scale_below_floor=0.0 → no scale_floor diagnosis."""
    m = _map_with_scale_floor(scale_below_floor=0.0)
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    floor_diag = [d for d in diagnoses if d.suggested_knob == "scale_floor_penalty"]
    assert not floor_diag


def test_scale_floor_action_mentions_canvas_resize() -> None:
    """Suggested action for scale_floor error must point to canvas resize, not knob bump."""
    m = _map_with_scale_floor(scale_below_floor=0.1)  # scale ≈ 0.4
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    # Filter to ERROR severity scale_floor diagnoses from _diagnose_scale_floor
    # (the dominant-axis heuristic may also fire a WARNING for the same knob, but
    # its suggested_action is generic — we care about the _diagnose_scale_floor entry)
    floor_error_diag = [
        d for d in diagnoses if d.suggested_knob == "scale_floor_penalty" and d.severity == "error"
    ]
    assert floor_error_diag, "expected at least one ERROR scale_floor_penalty diagnosis"
    action = floor_error_diag[0].suggested_action or ""
    assert "canvas" in action.lower()
    assert "Bumping the knob does NOT fix root cause" in action


def test_scale_floor_no_canvas_fit_axis_returns_empty() -> None:
    """When the canvas_fit axis is absent entirely, scale_floor is silent."""
    link_terms: tuple[TermContribution, ...] = (_term("crossings", 100.0, 50.0),)
    axes = (
        AxisBreakdown(
            axis_name="link_clarity",
            total=5000.0,
            pct_of_score=100.0,
            terms=link_terms,
        ),
    )
    m = MapExplain(
        map_name="no-canvas-axis",
        canvas_width=1920,
        canvas_height=1080,
        canvas_aspect_target=1.78,
        canvas_aspect_actual=1.78,
        aspect_deviation=0.0,
        winner_score=5000.0,
        score_axes=axes,
        alt_candidates=(),
        pareto_size=3,
    )
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    assert not any(d.suggested_knob == "scale_floor_penalty" for d in diagnoses)


def test_overflow_no_container_respect_axis_returns_empty() -> None:
    """When the container_respect axis is missing, overflow heuristic is silent."""
    # Build a MapExplain with no container_respect axis at all
    link_terms: tuple[TermContribution, ...] = (_term("crossings", 100.0, 50.0),)
    total = 5000.0
    axes = (
        AxisBreakdown(
            axis_name="link_clarity",
            total=5000.0,
            pct_of_score=100.0,
            terms=link_terms,
        ),
    )
    m = MapExplain(
        map_name="no-container-axis",
        canvas_width=1920,
        canvas_height=1080,
        canvas_aspect_target=1.78,
        canvas_aspect_actual=1.78,
        aspect_deviation=0.0,
        winner_score=total,
        score_axes=axes,
        alt_candidates=(),
        pareto_size=3,
    )
    fe = _make_fixture((m,))
    diagnoses = diagnose(fe)
    assert not any(
        d.suggested_knob in ("child_overflow_penalty", "host_outside_container_penalty")
        for d in diagnoses
    )
