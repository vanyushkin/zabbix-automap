"""Tests for the pure-API test-data cleanup core."""

from __future__ import annotations

from unittest.mock import MagicMock

from zabbix_automap.cleanup.data import clean_test_data


def _fake_zapi(
    *,
    hosts: list[dict[str, object]] | None = None,
    maps: list[dict[str, object]] | None = None,
    images: list[dict[str, object]] | None = None,
) -> MagicMock:
    z = MagicMock()
    z.host.get.return_value = hosts or []
    z.map.get.return_value = maps or []
    z.image.get.return_value = images or []
    z.host.delete.return_value = None
    z.map.delete.return_value = None
    z.image.delete.return_value = None
    return z


def test_clean_test_data_removes_tagged_hosts() -> None:
    z = _fake_zapi(
        hosts=[
            {
                "hostid": "1",
                "host": "test-router",
                "tags": [{"tag": "automap.test", "value": "test-x"}],
            },
            {
                "hostid": "2",
                "host": "real-router",
                "tags": [{"tag": "automap.role", "value": "router"}],
            },
        ],
    )
    report = clean_test_data(z, tag_prefix="test-")
    z.host.delete.assert_called_once_with("1")
    assert report.hosts_removed == 1
    assert report.hosts_skipped == 0


def test_clean_test_data_removes_marked_maps() -> None:
    z = _fake_zapi(
        maps=[
            {
                "sysmapid": "10",
                "name": "test-automap-default",
                "description": "[automap-managed-test] x",
            },
            {"sysmapid": "11", "name": "MyMap", "description": ""},
        ],
    )
    report = clean_test_data(z, map_marker="[automap-managed-test]")
    z.map.delete.assert_called_once_with("10")
    assert report.maps_removed == 1


def test_clean_test_data_removes_orphan_automap_images() -> None:
    z = _fake_zapi(
        images=[
            {"imageid": "100", "name": "Automap_Waypoint_24"},
            {"imageid": "101", "name": "Server_(48)"},
        ],
    )
    report = clean_test_data(z, image_name_prefix="Automap_")
    z.image.delete.assert_called_once_with("100")
    assert report.images_removed == 1


def test_clean_test_data_idempotent_when_empty() -> None:
    z = _fake_zapi()
    report = clean_test_data(z)
    assert report.hosts_removed == 0
    assert report.maps_removed == 0
    assert report.images_removed == 0
    z.host.delete.assert_not_called()
    z.map.delete.assert_not_called()
    z.image.delete.assert_not_called()
