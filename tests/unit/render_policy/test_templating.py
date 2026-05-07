"""Tests for safe label-template rendering."""

from __future__ import annotations

from zabbix_automap.render_policy.templating import render_label


def test_simple_substitution() -> None:
    assert render_label("Hello ${name}", {"name": "world"}) == "Hello world"


def test_multiple_vars() -> None:
    result = render_label("${greeting}, ${name}!", {"greeting": "Hi", "name": "Bob"})
    assert result == "Hi, Bob!"


def test_unknown_vars_pass_through() -> None:
    # safe_substitute leaves unknown placeholders untouched
    assert render_label("Hello ${missing}", {}) == "Hello ${missing}"


def test_empty_template() -> None:
    assert render_label("", {"name": "world"}) == ""


def test_template_with_no_vars() -> None:
    assert render_label("plain text", {"name": "world"}) == "plain text"


def test_non_string_values_coerced() -> None:
    # ints, floats, etc. should be str()-coerced before substitution
    assert render_label("count=${n}", {"n": 42}) == "count=42"
    assert render_label("ratio=${r}", {"r": 1.5}) == "ratio=1.5"


def test_dollar_dollar_escapes_to_literal_dollar() -> None:
    # $$ in string.Template renders as a literal $
    assert render_label("price: $$${amount}", {"amount": "10"}) == "price: $10"
