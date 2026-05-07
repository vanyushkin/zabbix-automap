"""Tests for automap_cleanup module."""

from __future__ import annotations

from unittest.mock import MagicMock

from zabbix_utils.exceptions import APIRequestError

from zabbix_automap.cleanup.automap_cleanup import (
    AutomapCleanupReport,
    cleanup_hosts_by_tag,
    cleanup_maps,
    run_cleanup,
)
from zabbix_automap.contracts import CleanupReport
from zabbix_automap.renderers._testing import CapturingMapRenderer


def test_cleanup_maps_delegates_to_renderer() -> None:
    """cleanup_maps delegates to renderer.cleanup()."""
    renderer = CapturingMapRenderer()
    report = cleanup_maps(renderer, "[automap-managed]")
    assert isinstance(report, CleanupReport)
    assert renderer.cleanup_calls == ["[automap-managed]"]


def test_cleanup_hosts_by_tag_deletes_matching() -> None:
    """cleanup_hosts_by_tag deletes hosts whose tag[tag_key] startswith value_prefix."""
    zapi = MagicMock()
    zapi.host.get.return_value = [
        {
            "hostid": "1",
            "host": "h1",
            "tags": [{"tag": "automap.test", "value": "test-acme"}],
        },
        {
            "hostid": "2",
            "host": "h2",
            "tags": [{"tag": "automap.test", "value": "test-globex"}],
        },
        {"hostid": "3", "host": "h3", "tags": [{"tag": "other", "value": "value"}]},
    ]

    removed, skipped, errors = cleanup_hosts_by_tag(zapi, "automap.test", "test-")

    assert removed == 2
    assert skipped == 0
    assert errors == []
    zapi.host.delete.assert_called_once_with("1", "2")


def test_cleanup_hosts_no_matches_returns_zero() -> None:
    """cleanup_hosts_by_tag returns 0 removed when no hosts match."""
    zapi = MagicMock()
    zapi.host.get.return_value = [
        {"hostid": "1", "host": "h1", "tags": [{"tag": "other", "value": "x"}]},
    ]
    removed, skipped, errors = cleanup_hosts_by_tag(zapi, "automap.test", "test-")
    assert removed == 0
    assert skipped == 0
    assert errors == []
    zapi.host.delete.assert_not_called()


def test_cleanup_hosts_handles_api_error() -> None:
    """cleanup_hosts_by_tag catches APIRequestError and reports it."""
    zapi = MagicMock()
    zapi.host.get.return_value = [
        {
            "hostid": "1",
            "host": "h1",
            "tags": [{"tag": "automap.test", "value": "test-x"}],
        },
    ]
    zapi.host.delete.side_effect = APIRequestError("bad request")

    removed, skipped, errors = cleanup_hosts_by_tag(zapi, "automap.test", "test-")

    assert removed == 0
    assert skipped == 1
    assert len(errors) == 1


def test_cleanup_hosts_skips_host_with_no_tags() -> None:
    """cleanup_hosts_by_tag skips hosts without tags key."""
    zapi = MagicMock()
    zapi.host.get.return_value = [
        {"hostid": "1", "host": "h1"},  # no tags key at all
    ]
    removed, _, _ = cleanup_hosts_by_tag(zapi, "automap.test", "test-")
    assert removed == 0


def test_cleanup_hosts_tag_value_is_coerced_to_str() -> None:
    """cleanup_hosts_by_tag converts tag value to string before checking prefix."""
    zapi = MagicMock()
    zapi.host.get.return_value = [
        {"hostid": "1", "host": "h1", "tags": [{"tag": "automap.test", "value": 123}]},
    ]
    removed, skipped, errors = cleanup_hosts_by_tag(zapi, "automap.test", "12")
    assert removed == 1
    assert skipped == 0
    assert errors == []


def test_run_cleanup_aggregates_both() -> None:
    """run_cleanup returns aggregated AutomapCleanupReport with both map and host results."""
    zapi = MagicMock()
    zapi.host.get.return_value = [
        {"hostid": "1", "host": "h", "tags": [{"tag": "automap.test", "value": "test-x"}]},
    ]
    renderer = CapturingMapRenderer()

    report = run_cleanup(
        zapi,
        renderer,
        map_marker="[automap-managed]",
        host_tag_key="automap.test",
        host_tag_value_prefix="test-",
    )

    assert isinstance(report, AutomapCleanupReport)
    assert report.hosts_removed == 1
    assert report.hosts_skipped == 0
    assert report.map_report.removed_maps == []
    assert renderer.cleanup_calls == ["[automap-managed]"]


def test_run_cleanup_collects_errors() -> None:
    """run_cleanup collects errors from both maps and hosts."""
    zapi = MagicMock()
    zapi.host.get.return_value = [
        {"hostid": "1", "host": "h", "tags": [{"tag": "automap.test", "value": "test-x"}]},
    ]
    zapi.host.delete.side_effect = APIRequestError("deletion failed")

    renderer = CapturingMapRenderer()
    report = run_cleanup(
        zapi,
        renderer,
        map_marker="[automap-managed]",
        host_tag_key="automap.test",
        host_tag_value_prefix="test-",
    )
    assert len(report.errors) == 1
    assert report.hosts_skipped == 1
