"""_resolve_icon picks the size closest to the requested size."""

from __future__ import annotations

from typing import cast
from unittest.mock import MagicMock

import pytest

from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer


def _renderer_with_images(names_to_ids: dict[str, str]) -> ZabbixSysmapRenderer:
    """Build a ZabbixSysmapRenderer whose image index is seeded from *names_to_ids*.

    Uses a MagicMock for the ZabbixAPI boundary — the same pattern used in
    ``test_zabbix_sysmap.py``. ``cast`` is used here to satisfy mypy strict
    without suppressions; MagicMock is structurally compatible at runtime.
    """
    from zabbix_utils import ZabbixAPI

    zapi = MagicMock()
    zapi.image.get.return_value = [{"name": n, "imageid": i} for n, i in names_to_ids.items()]
    return ZabbixSysmapRenderer(zapi=cast(ZabbixAPI, zapi))


@pytest.fixture
def renderer_with_clouds() -> ZabbixSysmapRenderer:
    return _renderer_with_images(
        {
            "Cloud_(24)": "1001",
            "Cloud_(64)": "1002",
            "Cloud_(96)": "1003",
            "Cloud_(128)": "1004",
            "Server_(48)": "149",
        }
    )


def test_cloud_at_48_resolves_to_64_not_server_fallback(
    renderer_with_clouds: ZabbixSysmapRenderer,
) -> None:
    # distances: |24-48|=24, |64-48|=16, |96-48|=48, |128-48|=80 → 64 wins
    assert renderer_with_clouds._resolve_icon("Cloud", 48) == "1002"


def test_cloud_at_96_resolves_exactly(
    renderer_with_clouds: ZabbixSysmapRenderer,
) -> None:
    assert renderer_with_clouds._resolve_icon("Cloud", 96) == "1003"


def test_cloud_at_24_resolves_exactly(
    renderer_with_clouds: ZabbixSysmapRenderer,
) -> None:
    assert renderer_with_clouds._resolve_icon("Cloud", 24) == "1001"


def test_cloud_at_80_ties_break_to_larger(
    renderer_with_clouds: ZabbixSysmapRenderer,
) -> None:
    # 80: |80-64|=16, |80-96|=16 → tie → larger (96) wins
    assert renderer_with_clouds._resolve_icon("Cloud", 80) == "1003"


def test_unknown_icon_falls_back(
    renderer_with_clouds: ZabbixSysmapRenderer,
) -> None:
    assert renderer_with_clouds._resolve_icon("DoesNotExist", 48) == "149"


def test_bare_name_used_when_no_sized_variants_exist() -> None:
    """When only a bare (unsized) icon exists, it is used as a fallback."""
    renderer = _renderer_with_images({"Server": "300"})
    assert renderer._resolve_icon("Server", 48) == "300"


def test_sized_preferred_over_bare_name_even_when_farther() -> None:
    """Sized variants are always preferred over bare names."""
    renderer = _renderer_with_images(
        {
            "Server": "100",
            "Server_(48)": "200",
        }
    )
    # Requesting size 24 — closest sized is 48, distance 24; bare is size 0.
    # Sized entry wins over bare name.
    assert renderer._resolve_icon("Server", 24) == "200"


def test_split_icon_name_with_valid_suffix() -> None:
    assert ZabbixSysmapRenderer._split_icon_name("Cloud_(64)") == ("Cloud", 64)


def test_split_icon_name_bare() -> None:
    assert ZabbixSysmapRenderer._split_icon_name("Server") == ("Server", 0)


def test_split_icon_name_malformed_suffix() -> None:
    # Malformed suffix (non-integer inside parens) treated as bare name.
    assert ZabbixSysmapRenderer._split_icon_name("Icon_(abc)") == ("Icon_(abc)", 0)
