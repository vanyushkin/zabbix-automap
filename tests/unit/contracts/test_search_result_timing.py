"""SearchResult must carry wall-clock duration so explain can surface per-scope timing."""

from __future__ import annotations

from dataclasses import fields

from zabbix_automap.contracts.search import SearchResult


def test_search_result_has_wall_clock_seconds_field() -> None:
    names = {f.name for f in fields(SearchResult)}
    assert "wall_clock_seconds" in names


def test_wall_clock_seconds_default_is_zero() -> None:
    # The field must have a default so existing in-test SearchResult constructions
    # don't break.
    wall_clock_field = next(f for f in fields(SearchResult) if f.name == "wall_clock_seconds")
    assert wall_clock_field.default == 0.0
