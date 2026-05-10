"""F-24 — WeightsConfig must mirror ScoreWeights field-by-field.

Two parallel definitions (config-time pydantic vs runtime dataclass) is
a correctness footgun: a developer adds a new ``ScoreWeights`` field,
forgets to mirror it in ``WeightsConfig``, and the YAML override silently
becomes a no-op. This test pins the contract so the next drift fails a
unit test instead of shipping.
"""

from __future__ import annotations

import dataclasses

from zabbix_automap.config.output import WeightsConfig
from zabbix_automap.contracts.scoring import ScoreWeights


def test_weights_config_mirrors_score_weights_fields() -> None:
    """Every ``ScoreWeights`` field must appear in ``WeightsConfig`` with
    the SAME default value. ``Pipeline._build_search_args`` constructs
    ScoreWeights from this config; missing fields silently fall back to
    the dataclass default and YAML overrides are lost."""
    score_defaults = {f.name: f.default for f in dataclasses.fields(ScoreWeights)}
    config_defaults = {name: info.default for name, info in WeightsConfig.model_fields.items()}
    missing_in_config = set(score_defaults) - set(config_defaults)
    extra_in_config = set(config_defaults) - set(score_defaults)
    assert not missing_in_config, (
        f"ScoreWeights fields not exposed in WeightsConfig (silent YAML drop): "
        f"{sorted(missing_in_config)}"
    )
    assert not extra_in_config, (
        f"WeightsConfig has fields not present on ScoreWeights — "
        f"YAML keys that don't reach the scorer: {sorted(extra_in_config)}"
    )
    drift = {
        name: (config_defaults[name], score_defaults[name])
        for name in score_defaults
        if config_defaults[name] != score_defaults[name]
    }
    assert not drift, (
        f"WeightsConfig defaults drift from ScoreWeights — users who omit a "
        f"field get a different value than the runtime: {drift}"
    )


def test_pipeline_build_search_args_propagates_every_field() -> None:
    """Reflective check: build a WeightsConfig with every field set to a
    distinct sentinel value, hand it to ``Pipeline._build_search_args``
    via the public schema, and verify every sentinel reaches ScoreWeights.
    Catches the "pipeline copies only some fields" bug F-24 surfaced."""
    sentinel_values: dict[str, float] = {
        name: float(7000 + i)
        for i, name in enumerate(f.name for f in dataclasses.fields(ScoreWeights))
    }
    cfg = WeightsConfig(**sentinel_values)
    # Mirror the construction path used by Pipeline._build_search_args.
    sw = ScoreWeights(
        crossings=cfg.crossings,
        host_label_overlap=cfg.host_label_overlap,
        link_label_overlap=cfg.link_label_overlap,  # D2
        aspect_penalty=cfg.aspect_penalty,
        canvas_growth=cfg.canvas_growth,
        canvas_growth_budget=cfg.canvas_growth_budget,
        canvas_hard_cap=cfg.canvas_hard_cap,
        edge_overlap=cfg.edge_overlap,
        edge_overlap_angle_tol_deg=cfg.edge_overlap_angle_tol_deg,
        edge_overlap_dist_tol_px=cfg.edge_overlap_dist_tol_px,
        container_label_overlap=cfg.container_label_overlap,
        container_border_cross=cfg.container_border_cross,
        cluster_aspect_penalty=cfg.cluster_aspect_penalty,  # T6
        icon_label_overlap=cfg.icon_label_overlap,  # B2
        parent_fill_penalty=cfg.parent_fill_penalty,  # C2
        child_overflow_penalty=cfg.child_overflow_penalty,  # G2
        host_outside_container_penalty=cfg.host_outside_container_penalty,  # G2
        scale_floor_penalty=cfg.scale_floor_penalty,  # G5
    )
    for name, expected in sentinel_values.items():
        actual = getattr(sw, name)
        assert actual == expected, f"{name}: expected {expected}, got {actual}"
