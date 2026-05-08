"""ZabbixSysmapRenderer populates all four iconid_* fields per element."""

from __future__ import annotations

from typing import cast

from zabbix_utils import ZabbixAPI

from zabbix_automap.contracts import (
    ElementVisual,
    Geometry,
    HierarchyNode,
    NodeMetadata,
    NodeType,
)
from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer


class _FakeImageEndpoint:
    def __init__(self, names_to_ids: dict[str, str]) -> None:
        self._n2i = names_to_ids

    def get(self, **_kwargs: object) -> list[dict[str, str]]:
        return [{"name": n, "imageid": i} for n, i in self._n2i.items()]


class _FakeImageZapi:
    def __init__(self, names_to_ids: dict[str, str]) -> None:
        self._image = _FakeImageEndpoint(names_to_ids)

    @property
    def image(self) -> _FakeImageEndpoint:
        return self._image


def _renderer() -> ZabbixSysmapRenderer:
    fake = _FakeImageZapi(
        {
            "Server_(48)": "100",
            "Server_off_(48)": "101",
            "Server_disabled_(48)": "102",
            "Server_maintenance_(48)": "103",
        }
    )
    return ZabbixSysmapRenderer(zapi=cast(ZabbixAPI, fake))


def _node() -> HierarchyNode:
    return HierarchyNode(
        id="h",
        label="x",
        node_type=NodeType.HOST,
        metadata=NodeMetadata(),
        geometry=Geometry(x=0, y=0, width=48, height=48),
    )


def test_all_four_iconid_fields_populated_with_overrides() -> None:
    visual = ElementVisual(
        icon_id="Server",
        label_text="x",
        icon_off="Server_off",
        icon_disabled="Server_disabled",
        icon_maintenance="Server_maintenance",
    )
    n = _node()
    assert n.geometry is not None
    elt = _renderer()._leaf_selement(
        selementid="1",
        node=n,
        geom=n.geometry,
        visual=visual,
        ox=0,
        oy=0,
        scale=1.0,
        icon_size=48,
    )
    assert elt["iconid_off"] == "101"
    assert elt["iconid_on"] == "100"
    assert elt["iconid_disabled"] == "102"
    assert elt["iconid_maintenance"] == "103"


def test_overrides_default_to_icon_id_when_not_set() -> None:
    visual = ElementVisual(icon_id="Server", label_text="x")
    n = _node()
    assert n.geometry is not None
    elt = _renderer()._leaf_selement(
        selementid="1",
        node=n,
        geom=n.geometry,
        visual=visual,
        ox=0,
        oy=0,
        scale=1.0,
        icon_size=48,
    )
    assert elt["iconid_off"] == "100"
    assert elt["iconid_on"] == "100"
    assert elt["iconid_disabled"] == "100"
    assert elt["iconid_maintenance"] == "100"
