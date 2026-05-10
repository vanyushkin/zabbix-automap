"""ValidationReport math: drift_ratio, pass_threshold, count matches."""

from __future__ import annotations

from zabbix_automap.calibration.validation import (
    DEFAULT_PASS_THRESHOLD,
    build_validation_report,
)
from zabbix_automap.contracts.scoring import ScoreWeights


def test_drift_ratio_zero_when_match() -> None:
    report = build_validation_report(
        fixture="x.yaml",
        weights=ScoreWeights(),
        in_memory_overlap_px=100,
        dom_overlap_px=100,
        in_memory_icon_count=10,
        dom_icon_count=10,
        in_memory_label_count=10,
        dom_label_count=10,
    )
    assert report.drift_ratio == 0.0
    assert report.pass_threshold is True
    assert report.icon_count_match is True
    assert report.label_count_match is True


def test_drift_ratio_when_dom_higher() -> None:
    report = build_validation_report(
        fixture="x.yaml",
        weights=ScoreWeights(),
        in_memory_overlap_px=100,
        dom_overlap_px=130,
        in_memory_icon_count=10,
        dom_icon_count=10,
        in_memory_label_count=10,
        dom_label_count=10,
    )
    assert report.drift_ratio == 0.3
    assert report.pass_threshold is True  # 0.3 < 0.5


def test_drift_above_threshold_fails() -> None:
    report = build_validation_report(
        fixture="x.yaml",
        weights=ScoreWeights(),
        in_memory_overlap_px=10,
        dom_overlap_px=100,
        in_memory_icon_count=10,
        dom_icon_count=10,
        in_memory_label_count=10,
        dom_label_count=10,
    )
    assert report.drift_ratio == 9.0
    assert report.pass_threshold is False


def test_in_memory_zero_uses_one_as_floor() -> None:
    report = build_validation_report(
        fixture="x.yaml",
        weights=ScoreWeights(),
        in_memory_overlap_px=0,
        dom_overlap_px=5,
        in_memory_icon_count=10,
        dom_icon_count=10,
        in_memory_label_count=10,
        dom_label_count=10,
    )
    assert report.drift_ratio == 5.0  # |5 - 0| / max(0, 1) = 5


def test_count_mismatch_fails_threshold() -> None:
    """Even if pixel drift is small, mismatched counts mean harness compares apples to oranges."""
    report = build_validation_report(
        fixture="x.yaml",
        weights=ScoreWeights(),
        in_memory_overlap_px=100,
        dom_overlap_px=110,
        in_memory_icon_count=10,
        dom_icon_count=8,  # mismatch
        in_memory_label_count=10,
        dom_label_count=10,
    )
    assert report.icon_count_match is False
    assert report.pass_threshold is False  # count mismatch overrides drift


def test_default_pass_threshold_is_half() -> None:
    assert DEFAULT_PASS_THRESHOLD == 0.5
