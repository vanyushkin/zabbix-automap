"""Tests for orphan-image cleanup."""

from __future__ import annotations

from unittest.mock import MagicMock

from zabbix_automap.cleanup.automap_cleanup import remove_orphan_assets


def _fake_zapi(
    *,
    images: list[dict[str, str]] | None = None,
    maps: list[dict[str, list[dict[str, str]]]] | None = None,
) -> MagicMock:
    z = MagicMock()
    z.image.get.return_value = images or []
    z.map.get.return_value = maps or []
    z.image.delete.return_value = None
    return z


def test_remove_orphan_assets_deletes_unused_automap_images() -> None:
    z = _fake_zapi(
        images=[
            {"imageid": "100", "name": "Automap_Waypoint_(24)"},
            {"imageid": "101", "name": "Automap_Proxy_(48)"},
            {"imageid": "102", "name": "Server_(48)"},  # not Automap_, ignored
        ],
        maps=[
            {"selements": [{"iconid_off": "100"}]},  # references Waypoint, not Proxy
        ],
    )
    n = remove_orphan_assets(z)
    z.image.delete.assert_called_once_with("101")
    assert n == 1


def test_remove_orphan_assets_no_op_when_all_in_use() -> None:
    z = _fake_zapi(
        images=[{"imageid": "100", "name": "Automap_Waypoint_(24)"}],
        maps=[{"selements": [{"iconid_off": "100"}]}],
    )
    n = remove_orphan_assets(z)
    z.image.delete.assert_not_called()
    assert n == 0


def test_remove_orphan_assets_idempotent_on_empty() -> None:
    z = _fake_zapi(images=[], maps=[])
    n = remove_orphan_assets(z)
    assert n == 0
    z.image.delete.assert_not_called()


def test_remove_orphan_assets_ignores_non_automap_images() -> None:
    z = _fake_zapi(
        images=[
            {"imageid": "200", "name": "Server_(48)"},
            {"imageid": "201", "name": "Router_(48)"},
        ],
        maps=[],
    )
    n = remove_orphan_assets(z)
    z.image.delete.assert_not_called()
    assert n == 0


def test_remove_orphan_assets_checks_all_iconid_fields() -> None:
    """Selements may reference images via iconid_on / iconid_disabled /
    iconid_maintenance in addition to iconid_off. All four count as 'in use'."""
    z = _fake_zapi(
        images=[
            {"imageid": "100", "name": "Automap_Proxy_(24)"},
            {"imageid": "101", "name": "Automap_RDP_(24)"},
            {"imageid": "102", "name": "Automap_Bastion_(24)"},
            {"imageid": "103", "name": "Automap_Waypoint_(24)"},
            {"imageid": "104", "name": "Automap_Orphan_(24)"},  # only this gets deleted
        ],
        maps=[
            {
                "selements": [
                    {"iconid_off": "100", "iconid_on": "101"},
                    {"iconid_disabled": "102"},
                    {"iconid_maintenance": "103"},
                ]
            },
        ],
    )
    n = remove_orphan_assets(z)
    z.image.delete.assert_called_once_with("104")
    assert n == 1


def test_remove_orphan_assets_handles_api_error_softly() -> None:
    """API failure during image.delete returns 0, doesn't raise."""
    from zabbix_utils.exceptions import APIRequestError

    z = _fake_zapi(
        images=[{"imageid": "999", "name": "Automap_Orphan_(24)"}],
        maps=[],
    )
    z.image.delete.side_effect = APIRequestError("boom")
    n = remove_orphan_assets(z)
    assert n == 0
