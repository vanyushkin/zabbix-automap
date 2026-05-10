"""Parity tests for knob_registry — every calibration axis must have a KnobInfo."""

from __future__ import annotations


def test_knob_registry_matches_axis_names() -> None:
    """Every calibration axis must have a KnobInfo. Adding a new ScoreWeight without
    registering it fails this test — protects observability from going stale."""
    from zabbix_automap.calibration.contracts import _AXIS_NAMES
    from zabbix_automap.observability.knob_registry import all_knob_names

    assert set(_AXIS_NAMES) == set(all_knob_names())


def test_knob_registry_default_matches_score_weights_default() -> None:
    """KnobInfo.default must equal ScoreWeights field default."""
    from zabbix_automap.contracts.scoring import ScoreWeights
    from zabbix_automap.observability.knob_registry import KNOBS

    sw = ScoreWeights()
    for name, info in KNOBS.items():
        actual = getattr(sw, name)
        assert info.default == actual, (
            f"{name}: KnobInfo.default {info.default} != ScoreWeights default {actual}"
        )


def test_knob_info_ranges_valid() -> None:
    """All KnobInfo entries have range_lo < range_hi and default within or at range."""
    from zabbix_automap.observability.knob_registry import KNOBS

    for name, info in KNOBS.items():
        assert info.range_lo < info.range_hi, f"{name}: range_lo >= range_hi"
        # default may be at range boundary (e.g. crossings default=50.0, range_lo=50.0)
        assert info.range_lo <= info.default <= info.range_hi, (
            f"{name}: default {info.default} outside [{info.range_lo}, {info.range_hi}]"
        )


def test_knob_lookup_by_name() -> None:
    """knob(name) returns the correct KnobInfo; unknown name raises KeyError."""
    from zabbix_automap.observability.knob_registry import knob

    info = knob("crossings")
    assert info.name == "crossings"
    assert info.layer == "connectivity"

    try:
        knob("nonexistent_weight")
        raise AssertionError("expected KeyError")
    except KeyError:
        pass
