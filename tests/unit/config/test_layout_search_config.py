"""Pydantic schema for LayoutSearchConfig + VariantConfig + multi-variant union."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from zabbix_automap.config.output import (
    CanvasConfig,
    LayoutSearchConfig,
    OutputConfig,
    VariantConfig,
)


def test_canvas_config_derives_aspect_ratio() -> None:
    c = CanvasConfig(width=1920, height=1080)
    assert abs(c.aspect_ratio - 16 / 9) < 1e-3


def test_layout_search_config_defaults() -> None:
    cfg = LayoutSearchConfig()
    assert cfg.strategy == "staged"
    assert cfg.canvas.width == 1920
    assert cfg.canvas.height == 1080
    # Phase E recalibration: crossings lowered to 50 (aspect-fitness now dominant).
    assert cfg.weights.crossings == 50.0
    assert cfg.weights.aspect_penalty == 120000.0
    assert cfg.weights.parent_fill_penalty == 10.0


def test_variant_config_inherits_search_defaults() -> None:
    v = VariantConfig(name="office", canvas=CanvasConfig(width=1920, height=1080))
    assert v.strategy is None  # falls back to parent search.strategy
    assert v.weights is None


def test_per_scope_single_variant_form() -> None:
    cfg = OutputConfig.model_validate(
        {
            "per_scope_layout_search": {
                "admin": {"strategy": "smart", "canvas": {"width": 3840, "height": 2160}},
            },
        }
    )
    admin_cfg = cfg.per_scope_layout_search["admin"]
    assert admin_cfg.strategy == "smart"


def test_per_scope_multi_variant_form() -> None:
    cfg = OutputConfig.model_validate(
        {
            "per_scope_layout_search": {
                "unscoped": {
                    "variants": [
                        {"name": "office", "canvas": {"width": 1920, "height": 1080}},
                        {"name": "wall", "canvas": {"width": 7680, "height": 4320}},
                    ],
                },
            },
        }
    )
    unscoped = cfg.per_scope_layout_search["unscoped"]
    assert len(unscoped.variants) == 2
    assert unscoped.variants[0].name == "office"
    assert unscoped.variants[1].canvas.width == 7680


def test_invalid_strategy_rejected() -> None:
    with pytest.raises(ValidationError):
        LayoutSearchConfig.model_validate({"strategy": "bogus"})


def test_max_iterations_zero_rejected() -> None:
    """``max_iterations=0`` is invalid: a search must run at least once."""
    with pytest.raises(ValidationError):
        LayoutSearchConfig.model_validate({"max_iterations": 0})


def test_max_iterations_negative_rejected() -> None:
    with pytest.raises(ValidationError):
        LayoutSearchConfig.model_validate({"max_iterations": -1})


def test_plateau_iterations_zero_rejected() -> None:
    with pytest.raises(ValidationError):
        LayoutSearchConfig.model_validate({"plateau_iterations": 0})


def test_wall_clock_seconds_zero_rejected() -> None:
    """``wall_clock_seconds=0`` would forbid all work; reject."""
    with pytest.raises(ValidationError):
        LayoutSearchConfig.model_validate({"wall_clock_seconds": 0})


def test_wall_clock_seconds_negative_rejected() -> None:
    with pytest.raises(ValidationError):
        LayoutSearchConfig.model_validate({"wall_clock_seconds": -1.0})


def test_variant_max_iterations_zero_rejected() -> None:
    with pytest.raises(ValidationError):
        VariantConfig.model_validate(
            {
                "name": "x",
                "canvas": {"width": 1920, "height": 1080},
                "max_iterations": 0,
            }
        )
