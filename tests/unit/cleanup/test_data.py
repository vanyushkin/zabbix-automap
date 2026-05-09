"""Tests for the pure-API test-data cleanup core."""

from __future__ import annotations

from unittest.mock import MagicMock

from zabbix_utils.exceptions import APIRequestError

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
                # Generator writes tag_prefix as the tag *name*, value "true"
                "tags": [{"tag": "test-visual-generated", "value": "true"}],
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


def test_clean_test_data_records_host_delete_error() -> None:
    z = _fake_zapi(
        hosts=[
            {
                "hostid": "1",
                "host": "test-router",
                # Generator writes tag_prefix as the tag *name*, value "true"
                "tags": [{"tag": "test-visual-generated", "value": "true"}],
            },
        ],
    )
    z.host.delete.side_effect = APIRequestError("boom")
    report = clean_test_data(z, tag_prefix="test-")
    assert report.hosts_removed == 0
    assert report.hosts_skipped == 1
    assert report.errors and "host.delete failed" in report.errors[0]


def test_clean_test_data_records_map_delete_error() -> None:
    z = _fake_zapi(
        maps=[
            {"sysmapid": "10", "name": "test-map", "description": "[automap-managed-test] x"},
        ],
    )
    z.map.delete.side_effect = APIRequestError("boom")
    report = clean_test_data(z, map_marker="[automap-managed-test]")
    assert report.maps_removed == 0
    assert report.errors and "map.delete failed" in report.errors[0]


def test_clean_test_data_records_image_delete_error() -> None:
    z = _fake_zapi(
        images=[
            {"imageid": "100", "name": "Automap_Waypoint_24"},
        ],
    )
    z.image.delete.side_effect = APIRequestError("boom")
    report = clean_test_data(z, image_name_prefix="Automap_")
    assert report.images_removed == 0
    assert report.errors and "image.delete failed" in report.errors[0]


def test_clean_test_data_accepts_iterable_of_markers() -> None:
    """Passing multiple markers wipes maps that match any of them — the
    calibration sweep relies on this to clear maps from fixtures with
    different ``automap_description_marker`` values."""
    z = _fake_zapi(
        maps=[
            {"sysmapid": "10", "name": "a", "description": "[automap-managed-test] x"},
            {"sysmapid": "11", "name": "b", "description": "[automap-managed-test-50] x"},
            {"sysmapid": "12", "name": "c", "description": "[automap-managed-test-gap] x"},
            {"sysmapid": "13", "name": "d", "description": "unrelated map"},
        ],
    )
    report = clean_test_data(
        z,
        map_marker=[
            "[automap-managed-test]",
            "[automap-managed-test-50]",
            "[automap-managed-test-gap]",
        ],
    )
    z.map.delete.assert_called_once_with("10", "11", "12")
    assert report.maps_removed == 3


def test_clean_test_data_name_prefix_fallback_catches_orphan_maps() -> None:
    """``map_name_prefix`` matches maps left without a description marker —
    typically orphans from aborted runs that the renderer never finished
    annotating."""
    z = _fake_zapi(
        maps=[
            # Marker present — should match via marker.
            {"sysmapid": "10", "name": "test-automap-x", "description": "[automap-managed-test]"},
            # Empty description but matches name prefix — should match via fallback.
            {"sysmapid": "11", "name": "test-automap-orphan", "description": ""},
            # No marker, no name match — must NOT be deleted.
            {"sysmapid": "12", "name": "production-map", "description": ""},
        ],
    )
    report = clean_test_data(
        z,
        map_marker="[automap-managed-test]",
        map_name_prefix="test-automap-",
    )
    z.map.delete.assert_called_once_with("10", "11")
    assert report.maps_removed == 2


def test_clean_test_data_name_prefix_default_off() -> None:
    """Without an explicit ``map_name_prefix``, an unmarked map matching the
    test name shape is preserved — defensive default for shared infra."""
    z = _fake_zapi(
        maps=[
            {"sysmapid": "11", "name": "test-automap-orphan", "description": ""},
        ],
    )
    report = clean_test_data(z, map_marker="[automap-managed-test]")
    z.map.delete.assert_not_called()
    assert report.maps_removed == 0
