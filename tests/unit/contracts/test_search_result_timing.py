"""SearchResult must carry wall-clock duration so explain can surface per-scope timing."""

from __future__ import annotations

from zabbix_automap.contracts.search import SearchResult


def test_search_result_has_wall_clock_seconds_field() -> None:
    fields = {f.name for f in SearchResult.__dataclass_fields__.values()}
    assert "wall_clock_seconds" in fields


def test_wall_clock_seconds_default_is_zero() -> None:
    # The field must have a default so existing in-test SearchResult constructions
    # don't break.
    default = SearchResult.__dataclass_fields__["wall_clock_seconds"].default
    assert default == 0.0
