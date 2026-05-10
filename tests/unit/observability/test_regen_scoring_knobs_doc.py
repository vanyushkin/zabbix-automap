"""Unit tests for observability/scripts/regen_scoring_knobs_doc.py.

All tests run without touching the filesystem or calling the real pipeline.
The three public helpers under test are:
  - _render_block(knob_name, sensitivity) -> str
  - _replace_block(content, knob_name, new_block) -> str
  - _aggregate_per_knob_sensitivity(reports) -> dict
"""

from __future__ import annotations

from zabbix_automap.observability.scripts.regen_scoring_knobs_doc import (
    _aggregate_per_knob_sensitivity,
    _render_block,
    _replace_block,
)
from zabbix_automap.observability.sensitivity import PerturbationResult, SensitivityReport

# ---------------------------------------------------------------------------
# _render_block
# ---------------------------------------------------------------------------


def test_render_block_with_sensitivity_data() -> None:
    """Block contains fixture name and max |Δ| value."""
    block = _render_block(
        "aspect_penalty",
        {"fixture": "visual_topology", "max_abs": 12345.0, "direction": "+50%"},
    )
    assert "visual_topology" in block
    assert "12345" in block
    assert "+50%" in block
    assert "auto-generated" in block.lower()


def test_render_block_when_no_sensitivity_data() -> None:
    """Block explains knob is not measurable when sensitivity is None."""
    block = _render_block("aspect_penalty", None)
    # The phrase "not measurable" OR "always at clamped bound" must appear.
    lower = block.lower()
    assert "not measurable" in lower or "always at clamped bound" in lower


def test_render_block_contains_today_date() -> None:
    """Block includes a date stamp in ISO-8601 format."""
    from datetime import date

    block = _render_block("crossings", {"fixture": "f", "max_abs": 1.0, "direction": "-50%"})
    assert date.today().isoformat() in block


# ---------------------------------------------------------------------------
# _replace_block — existing markers
# ---------------------------------------------------------------------------


def test_replace_block_existing_markers_replaces_content() -> None:
    """When markers exist, content between them is replaced with new_block."""
    src = (
        "before\n"
        "<!-- BEGIN AUTO-GENERATED: foo -->\n"
        "old content\n"
        "<!-- END AUTO-GENERATED: foo -->\n"
        "after"
    )
    result = _replace_block(src, "foo", "NEW")
    assert "NEW" in result
    assert "old content" not in result
    # Surrounding text preserved
    assert "before" in result
    assert "after" in result


def test_replace_block_existing_markers_preserves_tags() -> None:
    """Markers themselves must remain in the output."""
    src = "<!-- BEGIN AUTO-GENERATED: foo -->\nold\n<!-- END AUTO-GENERATED: foo -->"
    result = _replace_block(src, "foo", "NEW")
    assert "<!-- BEGIN AUTO-GENERATED: foo -->" in result
    assert "<!-- END AUTO-GENERATED: foo -->" in result


def test_replace_block_does_not_affect_other_knob_markers() -> None:
    """Replacing markers for 'foo' must not touch 'bar' markers."""
    src = (
        "<!-- BEGIN AUTO-GENERATED: foo -->\nfoo-old\n<!-- END AUTO-GENERATED: foo -->\n"
        "<!-- BEGIN AUTO-GENERATED: bar -->\nbar-old\n<!-- END AUTO-GENERATED: bar -->"
    )
    result = _replace_block(src, "foo", "foo-new")
    assert "foo-new" in result
    assert "foo-old" not in result
    assert "bar-old" in result  # bar block untouched


# ---------------------------------------------------------------------------
# _replace_block — missing markers (first-run injection)
# ---------------------------------------------------------------------------


def test_replace_block_missing_markers_injects_begin_end_tags() -> None:
    """When markers don't exist, they are injected after the knob heading."""
    src = "## foo\nintro line\n\n## bar\nother content\n"
    result = _replace_block(src, "foo", "NEWBLOCK")
    assert "<!-- BEGIN AUTO-GENERATED: foo -->" in result
    assert "<!-- END AUTO-GENERATED: foo -->" in result
    assert "NEWBLOCK" in result


def test_replace_block_missing_markers_preserves_hand_written_content() -> None:
    """Hand-written intro content under the heading must be preserved."""
    src = "## foo\nhand-written intro\n\n## bar\n"
    result = _replace_block(src, "foo", "AUTO")
    assert "hand-written intro" in result


def test_replace_block_missing_markers_appends_at_end_when_no_heading() -> None:
    """When even the heading is absent, the block is appended at end of file."""
    src = "# Title\n\nsome content\n"
    result = _replace_block(src, "nonexistent_knob", "AUTO")
    assert "<!-- BEGIN AUTO-GENERATED: nonexistent_knob -->" in result
    assert "AUTO" in result


# ---------------------------------------------------------------------------
# _aggregate_per_knob_sensitivity
# ---------------------------------------------------------------------------


def _make_perturbation(
    knob_name: str,
    direction: str,
    map_deltas: dict[str, float],
) -> PerturbationResult:
    return PerturbationResult(
        knob_name=knob_name,
        layer="structure",
        direction=direction,
        perturbed_value=1.0,
        map_deltas=map_deltas,
        winner_changed_per_map={},
    )


def _make_report(fixture_name: str, perturbations: list[PerturbationResult]) -> SensitivityReport:
    return SensitivityReport(
        fixture_name=fixture_name,
        baseline_scores={"m": 100.0},
        perturbations=tuple(perturbations),
    )


def test_aggregate_picks_largest_abs_delta_across_fixtures() -> None:
    """When the same knob appears in two fixtures, the larger |Δ| wins."""
    reports = {
        "fixture_a": _make_report(
            "fixture_a",
            [_make_perturbation("aspect_penalty", "+50%", {"m": 5000.0})],
        ),
        "fixture_b": _make_report(
            "fixture_b",
            [_make_perturbation("aspect_penalty", "+50%", {"m": 20000.0})],
        ),
    }
    result = _aggregate_per_knob_sensitivity(reports)
    assert result["aspect_penalty"]["fixture"] == "fixture_b"
    assert float(result["aspect_penalty"]["max_abs"]) == 20000.0  # type: ignore[arg-type]


def test_aggregate_ignores_zero_delta_perturbations() -> None:
    """Perturbations where every map delta is 0 must not appear in output."""
    reports = {
        "fixture_a": _make_report(
            "fixture_a",
            [_make_perturbation("crossings", "+50%", {"m": 0.0})],
        ),
    }
    result = _aggregate_per_knob_sensitivity(reports)
    assert "crossings" not in result


def test_aggregate_handles_negative_deltas_via_abs() -> None:
    """Negative deltas are compared by |Δ| — a delta of -9000 beats +1000."""
    reports = {
        "f": _make_report(
            "f",
            [
                _make_perturbation("edge_overlap", "-50%", {"m": -9000.0}),
                _make_perturbation("edge_overlap", "+50%", {"m": 1000.0}),
            ],
        ),
    }
    result = _aggregate_per_knob_sensitivity(reports)
    assert float(result["edge_overlap"]["max_abs"]) == 9000.0  # type: ignore[arg-type]


def test_aggregate_empty_reports() -> None:
    """Empty reports dict must return empty dict without error."""
    result = _aggregate_per_knob_sensitivity({})
    assert result == {}


def test_aggregate_multi_map_picks_largest_abs_across_maps() -> None:
    """When multiple maps exist, aggregate uses the max |Δ| per-map in the perturbation."""
    perturbation = PerturbationResult(
        knob_name="aspect_penalty",
        layer="structure",
        direction="+50%",
        perturbed_value=330_000.0,
        map_deltas={"map_a": 1000.0, "map_b": 8000.0},
        winner_changed_per_map={},
    )
    reports = {
        "fixture_x": SensitivityReport(
            fixture_name="fixture_x",
            baseline_scores={"map_a": 100.0, "map_b": 200.0},
            perturbations=(perturbation,),
        )
    }
    result = _aggregate_per_knob_sensitivity(reports)
    assert float(result["aspect_penalty"]["max_abs"]) == 8000.0  # type: ignore[arg-type]
