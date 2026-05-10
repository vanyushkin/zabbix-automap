"""I1: _filter_hosts_by_tag_prefix — keep only hosts with at least one matching tag prefix."""

from __future__ import annotations

from zabbix_automap.contracts.facts import RawHostFacts
from zabbix_automap.sources.zabbix import _filter_hosts_by_tag_prefix


def _host(name: str, tags: list[str]) -> RawHostFacts:
    return RawHostFacts(
        source="zabbix",
        host_id="1",
        technical_name=name,
        display_name=name,
        tags={t: [""] for t in tags},
    )


def test_no_filter_returns_all() -> None:
    hosts = [_host("a", []), _host("b", ["automap.primitive"])]
    result = _filter_hosts_by_tag_prefix(hosts, None)
    assert len(result) == 2


def test_filter_keeps_matching_only() -> None:
    hosts = [
        _host("zabbix-server", []),  # no tags — excluded
        _host("hyp-mos-00", ["automap.primitive"]),  # matches — included
        _host("router-mos", ["automap.peer", "client.acme"]),  # matches — included
        _host("upstream-system", ["client.upstream"]),  # no automap tag — excluded
    ]
    result = _filter_hosts_by_tag_prefix(hosts, "automap.")
    names = [h.technical_name for h in result]
    assert names == ["hyp-mos-00", "router-mos"]


def test_filter_matches_tag_name_prefix_only() -> None:
    """Filter on tag NAME prefix only (not value). 'automap.' matches 'automap.primitive'."""
    hosts = [_host("a", ["automap.primitive"])]
    assert len(_filter_hosts_by_tag_prefix(hosts, "automap.")) == 1


def test_filter_empty_prefix_matches_all_tagged() -> None:
    """Empty-string prefix: every host with at least one tag passes."""
    hosts = [
        _host("no-tags", []),
        _host("has-tag", ["some.tag"]),
    ]
    result = _filter_hosts_by_tag_prefix(hosts, "")
    names = [h.technical_name for h in result]
    assert names == ["has-tag"]


def test_filter_none_preserves_tagless_hosts() -> None:
    """None prefix keeps hosts that have no tags (opt-in, no default filtering)."""
    hosts = [_host("bare", [])]
    result = _filter_hosts_by_tag_prefix(hosts, None)
    assert len(result) == 1


def test_filter_returns_empty_when_no_match() -> None:
    hosts = [_host("zabbix-server", []), _host("other", ["client.acme"])]
    result = _filter_hosts_by_tag_prefix(hosts, "automap.")
    assert result == []
