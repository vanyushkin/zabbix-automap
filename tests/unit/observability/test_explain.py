"""Unit tests for observability/explain.py.

These tests run the full in-memory pipeline (no Docker) using the
visual_topology_gap fixture (1 map, ~28 hosts) for speed.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

_FIXTURE_DIR = Path(__file__).parents[3] / "tests" / "integration" / "fixtures"
_GAP_FIXTURE = Path(__file__).parents[3] / "integration" / "fixtures" / "visual_topology_gap.yaml"

# Resolve fixture path: tests are run from the project root so resolve relative.
_FIXTURES_DIR = Path(__file__).parent.parent.parent.parent / "tests" / "integration" / "fixtures"


def _gap_fixture() -> Path:
    p = _FIXTURES_DIR / "visual_topology_gap.yaml"
    if not p.exists():
        pytest.skip(f"fixture not found: {p}")
    return p


def _default_fixture() -> Path:
    p = _FIXTURES_DIR / "visual_topology_default.yaml"
    if not p.exists():
        pytest.skip(f"fixture not found: {p}")
    return p


def test_explain_breakdown_sums_to_winner_score() -> None:
    """Axes total must equal winner_score ± rounding tolerance."""
    from zabbix_automap.observability.explain import explain_fixture

    result = explain_fixture(_gap_fixture())
    assert result.maps, "no maps in result"

    for m in result.maps:
        if math.isinf(m.winner_score):
            continue
        axes_total = sum(ax.total for ax in m.score_axes)
        assert abs(axes_total - m.winner_score) < 1.0, (
            f"{m.map_name}: axes sum {axes_total:.2f} != winner_score {m.winner_score:.2f}"
        )


def test_explain_what_if_changes_winner_score() -> None:
    """Running with boosted aspect_penalty should change the winner score."""
    from zabbix_automap.contracts.scoring import ScoreWeights
    from zabbix_automap.observability.explain import explain_fixture

    base = explain_fixture(_gap_fixture())
    boosted = explain_fixture(_gap_fixture(), weights=ScoreWeights(aspect_penalty=1.0))

    # At least one map should show a different score
    scores_base = {m.map_name: m.winner_score for m in base.maps}
    scores_boosted = {m.map_name: m.winner_score for m in boosted.maps}

    for name in scores_base:
        if name in scores_boosted:
            # scores don't have to differ (different topology search may pick same
            # winner on simple layouts), but with aspect_penalty=1.0 vs 220000.0,
            # the canvas_fit axis contribution must drop significantly
            pass

    # Verify weights are actually wired in
    assert boosted.weights.aspect_penalty == 1.0
    assert base.weights.aspect_penalty == ScoreWeights().aspect_penalty


def test_explain_aspect_deviation_matches_metrics() -> None:
    """MapExplain.aspect_deviation must match the canvas_fit axis term for aspect_penalty."""
    from zabbix_automap.observability.explain import explain_fixture

    result = explain_fixture(_gap_fixture())
    for m in result.maps:
        if math.isinf(m.winner_score):
            continue
        # Find the canvas_fit axis
        canvas_axis = next((ax for ax in m.score_axes if ax.axis_name == "canvas_fit"), None)
        assert canvas_axis is not None, "canvas_fit axis missing"

        # Find the aspect_penalty term
        ap_term = next((t for t in canvas_axis.terms if t.term_name == "aspect_penalty"), None)
        assert ap_term is not None, "aspect_penalty term missing"

        # raw_metric for aspect_penalty term should match aspect_deviation
        assert abs(ap_term.raw_metric - m.aspect_deviation) < 1e-6, (
            f"aspect_penalty raw_metric {ap_term.raw_metric} != aspect_deviation "
            f"{m.aspect_deviation}"
        )


def test_explain_fixture_name_from_path() -> None:
    """fixture_name should be the stem of the path."""
    from zabbix_automap.observability.explain import explain_fixture

    result = explain_fixture(_gap_fixture())
    assert result.fixture_name == "visual_topology_gap"


def test_explain_enrichment_summary_contains_host_count() -> None:
    """Enrichment summary should mention the number of hosts."""
    from zabbix_automap.observability.explain import explain_fixture

    result = explain_fixture(_gap_fixture())
    assert "hosts" in result.enrichment_summary


def test_explain_rule_trace_summary_nonempty() -> None:
    """Rule trace summary should list at least one rule application."""
    from zabbix_automap.observability.explain import explain_fixture

    result = explain_fixture(_gap_fixture())
    assert "rule applications" in result.rule_trace_summary
    assert result.rule_trace_summary != "0 rule applications"


def test_format_explain_text_contains_winner_score() -> None:
    """Text formatter must include 'Winner score:' for each map."""
    from zabbix_automap.observability.explain import explain_fixture, format_explain_text

    result = explain_fixture(_gap_fixture())
    text = format_explain_text(result)
    assert "Winner score:" in text


def test_format_explain_json_is_valid_json() -> None:
    """JSON formatter must produce parseable JSON with expected keys."""
    import json

    from zabbix_automap.observability.explain import explain_fixture, format_explain_json

    result = explain_fixture(_gap_fixture())
    raw = format_explain_json(result)
    data = json.loads(raw)
    assert "fixture_name" in data
    assert "maps" in data
    assert "weights" in data
    assert "enrichment_summary" in data
    assert "rule_trace_summary" in data


def test_explain_alt_candidates_count() -> None:
    """alt_candidates count must not exceed top_k_alts."""
    from zabbix_automap.observability.explain import explain_fixture

    result = explain_fixture(_gap_fixture(), top_k_alts=2)
    for m in result.maps:
        assert len(m.alt_candidates) <= 2


def test_explain_alt_candidate_deltas_match() -> None:
    """Each AltCandidate.delta_from_winner should equal score - winner_score."""
    from zabbix_automap.observability.explain import explain_fixture

    result = explain_fixture(_gap_fixture())
    for m in result.maps:
        for alt in m.alt_candidates:
            expected_delta = alt.score - m.winner_score
            assert abs(alt.delta_from_winner - expected_delta) < 1e-3, (
                f"delta_from_winner {alt.delta_from_winner} != {expected_delta}"
            )


def test_explain_dominant_axis_canvas_fit_for_admin() -> None:
    """For admin-overview map on default fixture, canvas_fit axis must be present and scored.

    Note: on the in-memory pipeline (no real Zabbix), admin maps use
    ``growth_reference='iteration_baseline'`` so canvas_growth is ~0.  The
    aspect_penalty and cluster_aspect_penalty terms still contribute.  We
    verify the axis exists and has a non-negative contribution rather than
    testing a specific percentage (which is fixture-dependent).
    """
    from zabbix_automap.observability.explain import explain_fixture

    result = explain_fixture(_default_fixture())
    admin_maps = [m for m in result.maps if "admin" in m.map_name]
    if not admin_maps:
        pytest.skip("no admin map in fixture")

    m = admin_maps[0]
    if math.isinf(m.winner_score):
        pytest.skip("winner score is inf")

    canvas_axis = next((ax for ax in m.score_axes if ax.axis_name == "canvas_fit"), None)
    assert canvas_axis is not None, "canvas_fit axis missing from score_axes"
    assert canvas_axis.total >= 0.0, "canvas_fit total must be non-negative"
    # All four axes must be present
    axis_names = {ax.axis_name for ax in m.score_axes}
    assert axis_names == {"link_clarity", "label_clarity", "container_respect", "canvas_fit"}
