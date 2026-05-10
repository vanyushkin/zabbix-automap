"""Unit tests for canvas-strategy resolution when is_variant=True.

Phase H2: multi-variant scopes must use ``fit_to_screen`` so each
variant's configured canvas dimensions are honoured.  Without this fix
all variants would get ``fit_to_content`` (admin/unscoped historical
default) and render identically regardless of configured canvas size.
"""

from __future__ import annotations

from zabbix_automap.layout.search.staged import (
    _scope_canvas_choices,
    _scope_canvas_strategy,
)


def test_unscoped_with_variants_gets_fit_to_screen() -> None:
    """Multi-variant unscoped scope uses fit_to_screen so variants honour canvas dims."""
    assert _scope_canvas_strategy("unscoped", is_variant=True) == "fit_to_screen"


def test_unscoped_without_variants_keeps_fit_to_content() -> None:
    """Single-variant unscoped scope keeps existing fit_to_content default."""
    assert _scope_canvas_strategy("unscoped", is_variant=False) == "fit_to_content"


def test_admin_with_variants_gets_fit_to_screen() -> None:
    """Multi-variant admin scope uses fit_to_screen."""
    assert _scope_canvas_strategy("admin", is_variant=True) == "fit_to_screen"


def test_admin_without_variants_keeps_fit_to_content() -> None:
    """Single-variant admin scope keeps existing fit_to_content default."""
    assert _scope_canvas_strategy("admin", is_variant=False) == "fit_to_content"


def test_client_unaffected_by_is_variant() -> None:
    """Client always fit_to_screen anyway — is_variant flag is harmless."""
    assert _scope_canvas_strategy("client", is_variant=False) == "fit_to_screen"
    assert _scope_canvas_strategy("client", is_variant=True) == "fit_to_screen"


def test_variant_scope_canvas_choices_only_fit_to_screen() -> None:
    """Search strategies don't probe fit_to_content for variant scopes."""
    assert _scope_canvas_choices("unscoped", is_variant=True) == ("fit_to_screen",)
    assert _scope_canvas_choices("admin", is_variant=True) == ("fit_to_screen",)


def test_non_variant_unscoped_canvas_choices_only_fit_to_content() -> None:
    """Non-variant unscoped scope probes only fit_to_content (historical behaviour)."""
    assert _scope_canvas_choices("unscoped", is_variant=False) == ("fit_to_content",)


def test_non_variant_client_canvas_choices_include_both() -> None:
    """Non-variant client scope probes both strategies (F-14 alt-canvas probe)."""
    choices = _scope_canvas_choices("client", is_variant=False)
    assert "fit_to_screen" in choices
    assert "fit_to_content" in choices
