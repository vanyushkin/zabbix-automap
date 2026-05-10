"""Unit tests for observability/sensitivity.py.

All tests mock explain_fixture to avoid running the real pipeline (which
requires a fixture YAML + pipeline setup and takes ~2 min for the full
22-perturbation sweep).  We verify:
  - All KNOBS entries get exactly 2 perturbations each (- and +).
  - Perturbation values are clamped to declared KnobInfo range.
  - Map deltas are computed correctly from the mocked explain calls.
  - winner_changed heuristic fires on aspect_deviation diff > 0.05.
  - Text formatter produces a Markdown table.
  - JSON formatter produces valid JSON with expected structure.
  - Entries are sorted by max |Δ| descending.
  - Invalid perturbation_pct raises ValueError.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from zabbix_automap.contracts.scoring import ScoreWeights
from zabbix_automap.observability.explain import (
    AxisBreakdown,
    FixtureExplain,
    MapExplain,
)
from zabbix_automap.observability.knob_registry import KNOBS
from zabbix_automap.observability.sensitivity import (
    SensitivityReport,
    format_sensitivity_json,
    format_sensitivity_text,
    run_sensitivity_sweep,
)

# ── Helpers ───────────────────────────────────────────────────────────────────

_FIXTURE_PATH = Path("tests/integration/fixtures/visual_topology_default.yaml")

_MAP_NAME = "test-map"
_BASE_SCORE = 400_000.0
_PERTURBED_SCORE = 420_000.0


def _make_axis(name: str, total: float = 0.0) -> AxisBreakdown:
    return AxisBreakdown(axis_name=name, total=total, pct_of_score=0.0, terms=())


def _make_map_explain(
    map_name: str = _MAP_NAME,
    winner_score: float = _BASE_SCORE,
    aspect_deviation: float = 0.1,
) -> MapExplain:
    return MapExplain(
        map_name=map_name,
        canvas_width=1920,
        canvas_height=1080,
        canvas_aspect_target=1.78,
        canvas_aspect_actual=1.78,
        aspect_deviation=aspect_deviation,
        winner_score=winner_score,
        score_axes=(
            _make_axis("link_clarity"),
            _make_axis("label_clarity"),
            _make_axis("container_respect"),
            _make_axis("canvas_fit"),
        ),
        alt_candidates=(),
        pareto_size=3,
    )


def _make_fixture_explain(
    maps: tuple[MapExplain, ...],
    fixture_name: str = "visual_topology_default",
) -> FixtureExplain:
    return FixtureExplain(
        fixture_name=fixture_name,
        weights=ScoreWeights(),
        maps=maps,
        enrichment_summary="synthetic",
        rule_trace_summary="synthetic",
    )


def _make_baseline_explain() -> FixtureExplain:
    return _make_fixture_explain((_make_map_explain(),))


def _make_perturbed_explain(score: float = _PERTURBED_SCORE) -> FixtureExplain:
    return _make_fixture_explain((_make_map_explain(winner_score=score),))


# ── Core sweep tests ──────────────────────────────────────────────────────────


def test_sensitivity_perturbs_all_knobs() -> None:
    """Every knob in KNOBS gets at least 2 perturbations (- and +)."""
    with patch(
        "zabbix_automap.observability.sensitivity.explain_fixture",
        return_value=_make_baseline_explain(),
    ):
        report = run_sensitivity_sweep(_FIXTURE_PATH)

    knobs_seen = {p.knob_name for p in report.perturbations}
    assert set(KNOBS.keys()).issubset(knobs_seen), (
        f"Missing knobs: {set(KNOBS.keys()) - knobs_seen}"
    )


def test_sensitivity_produces_two_perturbations_per_knob() -> None:
    """Each knob should have exactly a '-50%' and a '+50%' entry."""
    with patch(
        "zabbix_automap.observability.sensitivity.explain_fixture",
        return_value=_make_baseline_explain(),
    ):
        report = run_sensitivity_sweep(_FIXTURE_PATH)

    from collections import Counter

    direction_counts: Counter[tuple[str, str]] = Counter(
        (p.knob_name, p.direction) for p in report.perturbations
    )
    for knob_name in KNOBS:
        assert direction_counts[(knob_name, "-50%")] == 1, f"missing -50% for {knob_name}"
        assert direction_counts[(knob_name, "+50%")] == 1, f"missing +50% for {knob_name}"


def test_sensitivity_clamps_to_range() -> None:
    """Perturbed values must never exceed KnobInfo.range_lo / range_hi."""
    with patch(
        "zabbix_automap.observability.sensitivity.explain_fixture",
        return_value=_make_baseline_explain(),
    ):
        report = run_sensitivity_sweep(_FIXTURE_PATH)

    for p in report.perturbations:
        info = KNOBS[p.knob_name]
        assert p.perturbed_value >= info.range_lo, (
            f"{p.knob_name} {p.direction}: {p.perturbed_value} < range_lo {info.range_lo}"
        )
        assert p.perturbed_value <= info.range_hi, (
            f"{p.knob_name} {p.direction}: {p.perturbed_value} > range_hi {info.range_hi}"
        )


def test_sensitivity_map_deltas_computed_correctly() -> None:
    """Δ winner_score should be perturbed_score - baseline_score."""
    baseline = _make_baseline_explain()
    perturbed = _make_perturbed_explain(_BASE_SCORE + 15_000.0)

    call_count = 0

    def _side_effect(*_args: object, **_kwargs: object) -> FixtureExplain:
        nonlocal call_count
        result = baseline if call_count == 0 else perturbed
        call_count += 1
        return result

    with patch(
        "zabbix_automap.observability.sensitivity.explain_fixture",
        side_effect=_side_effect,
    ):
        report = run_sensitivity_sweep(_FIXTURE_PATH)

    # All perturbations after baseline should show delta 15_000
    deltas = {p.map_deltas.get(_MAP_NAME, 0.0) for p in report.perturbations}
    assert 15_000.0 in deltas


def test_sensitivity_winner_changed_fires_on_large_aspect_diff() -> None:
    """winner_changed should be True when |aspect_deviation diff| > 0.05."""
    baseline = _make_fixture_explain((_make_map_explain(aspect_deviation=0.1),))
    perturbed = _make_fixture_explain((_make_map_explain(aspect_deviation=0.2),))

    call_count = 0

    def _side_effect(*_args: object, **_kwargs: object) -> FixtureExplain:
        nonlocal call_count
        result = baseline if call_count == 0 else perturbed
        call_count += 1
        return result

    with patch(
        "zabbix_automap.observability.sensitivity.explain_fixture",
        side_effect=_side_effect,
    ):
        report = run_sensitivity_sweep(_FIXTURE_PATH)

    changed_entries = [p for p in report.perturbations if p.winner_changed_per_map.get(_MAP_NAME)]
    assert changed_entries, "expected at least one winner_changed=True entry"


def test_sensitivity_winner_changed_silent_on_small_aspect_diff() -> None:
    """winner_changed should be False when |aspect_deviation diff| <= 0.05."""
    baseline = _make_fixture_explain((_make_map_explain(aspect_deviation=0.10),))
    perturbed = _make_fixture_explain((_make_map_explain(aspect_deviation=0.12),))

    def _always_close(*_args: object, **_kwargs: object) -> FixtureExplain:
        # Return alternating, but always small diff
        return baseline

    with patch(
        "zabbix_automap.observability.sensitivity.explain_fixture",
        side_effect=lambda *a, **kw: perturbed if kw.get("weights") is not None else baseline,
    ):
        report = run_sensitivity_sweep(_FIXTURE_PATH)

    # All aspect diffs are 0.02 — should not trigger winner_changed
    for p in report.perturbations:
        assert not p.winner_changed_per_map.get(_MAP_NAME, False), (
            f"{p.knob_name} {p.direction} unexpectedly shows winner_changed"
        )


def test_sensitivity_sorted_by_max_abs_delta_descending() -> None:
    """Report.perturbations must be sorted descending by max |Δ|."""
    with patch(
        "zabbix_automap.observability.sensitivity.explain_fixture",
        return_value=_make_baseline_explain(),
    ):
        report = run_sensitivity_sweep(_FIXTURE_PATH)

    max_deltas = [
        max((abs(d) for d in p.map_deltas.values()), default=0.0) for p in report.perturbations
    ]
    assert max_deltas == sorted(max_deltas, reverse=True)


def test_sensitivity_baseline_scores_populated() -> None:
    """baseline_scores should contain the map names from the baseline explain."""
    with patch(
        "zabbix_automap.observability.sensitivity.explain_fixture",
        return_value=_make_baseline_explain(),
    ):
        report = run_sensitivity_sweep(_FIXTURE_PATH)

    assert _MAP_NAME in report.baseline_scores
    assert report.baseline_scores[_MAP_NAME] == _BASE_SCORE


def test_sensitivity_fixture_name_from_path() -> None:
    """fixture_name in the report should match the stem of the fixture path."""
    with patch(
        "zabbix_automap.observability.sensitivity.explain_fixture",
        return_value=_make_baseline_explain(),
    ):
        report = run_sensitivity_sweep(_FIXTURE_PATH)

    assert report.fixture_name == "visual_topology_default"


def test_sensitivity_invalid_perturbation_pct_raises() -> None:
    """perturbation_pct outside (0, 1] must raise ValueError."""
    with patch(
        "zabbix_automap.observability.sensitivity.explain_fixture",
        return_value=_make_baseline_explain(),
    ):
        with pytest.raises(ValueError, match="perturbation_pct"):
            run_sensitivity_sweep(_FIXTURE_PATH, perturbation_pct=0.0)

        with pytest.raises(ValueError, match="perturbation_pct"):
            run_sensitivity_sweep(_FIXTURE_PATH, perturbation_pct=1.5)


def test_sensitivity_resilient_to_failing_perturbation() -> None:
    """If explain_fixture raises for a perturbation, that entry is skipped (no crash)."""
    call_count = 0

    def _flaky(*_args: object, **_kwargs: object) -> FixtureExplain:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return _make_baseline_explain()
        # Fail all subsequent calls
        raise RuntimeError("simulated pipeline failure")

    with patch(
        "zabbix_automap.observability.sensitivity.explain_fixture",
        side_effect=_flaky,
    ):
        report = run_sensitivity_sweep(_FIXTURE_PATH)

    # Should not crash; perturbations may be empty but report is returned
    assert isinstance(report, SensitivityReport)


# ── Text formatter tests ──────────────────────────────────────────────────────


def test_format_sensitivity_text_has_markdown_table() -> None:
    """Text output must contain a Markdown table (| separator rows)."""
    report = _build_minimal_report()
    text = format_sensitivity_text(report)
    assert "| knob |" in text
    assert "|---|" in text or "|---" in text


def test_format_sensitivity_text_has_header() -> None:
    """Text output must start with the fixture name header."""
    report = _build_minimal_report()
    text = format_sensitivity_text(report)
    assert "=== Sensitivity: test-fixture ===" in text


def test_format_sensitivity_text_has_baseline_section() -> None:
    """Text output must include 'Baseline winner scores:'."""
    report = _build_minimal_report()
    text = format_sensitivity_text(report)
    assert "Baseline winner scores:" in text
    assert _MAP_NAME in text


def test_format_sensitivity_text_has_summary_section() -> None:
    """Text output must include the 'Top 3 most sensitive knobs' summary."""
    report = _build_minimal_report()
    text = format_sensitivity_text(report)
    assert "Top 3 most sensitive knobs per map" in text


def test_format_sensitivity_text_empty_perturbations() -> None:
    """When there are no perturbations, text output handles gracefully."""
    report = SensitivityReport(
        fixture_name="empty",
        baseline_scores={_MAP_NAME: _BASE_SCORE},
        perturbations=(),
    )
    text = format_sensitivity_text(report)
    assert "=== Sensitivity: empty ===" in text
    assert "(no perturbation results)" in text


# ── JSON formatter tests ──────────────────────────────────────────────────────


def test_format_sensitivity_json_is_valid_json() -> None:
    """JSON output must parse without error."""
    report = _build_minimal_report()
    raw = format_sensitivity_json(report)
    data = json.loads(raw)
    assert isinstance(data, dict)


def test_format_sensitivity_json_has_expected_keys() -> None:
    """JSON output must contain 'fixture_name', 'baseline_scores', 'perturbations'."""
    report = _build_minimal_report()
    data = json.loads(format_sensitivity_json(report))
    assert "fixture_name" in data
    assert "baseline_scores" in data
    assert "perturbations" in data


def test_format_sensitivity_json_perturbation_fields() -> None:
    """Each perturbation entry must contain required keys."""
    report = _build_minimal_report()
    data = json.loads(format_sensitivity_json(report))
    required = {
        "knob",
        "layer",
        "direction",
        "perturbed_value",
        "map_deltas",
        "winner_changed_per_map",
    }
    for entry in data["perturbations"]:
        assert required.issubset(entry.keys()), f"missing keys in {entry}"


def test_format_sensitivity_json_empty_report() -> None:
    """Empty-perturbations report serialises cleanly."""
    report = SensitivityReport(
        fixture_name="empty",
        baseline_scores={},
        perturbations=(),
    )
    data = json.loads(format_sensitivity_json(report))
    assert data["perturbations"] == []
    assert data["baseline_scores"] == {}


# ── Helpers ───────────────────────────────────────────────────────────────────


def _build_minimal_report() -> SensitivityReport:
    """Build a SensitivityReport with one synthetic perturbation entry."""
    from zabbix_automap.observability.sensitivity import PerturbationResult

    return SensitivityReport(
        fixture_name="test-fixture",
        baseline_scores={_MAP_NAME: _BASE_SCORE},
        perturbations=(
            PerturbationResult(
                knob_name="aspect_penalty",
                layer="structure",
                direction="-50%",
                perturbed_value=110_000.0,
                map_deltas={_MAP_NAME: 20_000.0},
                winner_changed_per_map={_MAP_NAME: False},
            ),
            PerturbationResult(
                knob_name="aspect_penalty",
                layer="structure",
                direction="+50%",
                perturbed_value=330_000.0,
                map_deltas={_MAP_NAME: -5_000.0},
                winner_changed_per_map={_MAP_NAME: False},
            ),
        ),
    )
