"""Dashed LinkVisual.style maps to drawtype=4; solid style omits drawtype."""

from __future__ import annotations

from zabbix_automap.contracts import LinkVisual
from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer


def test_dashed_style_emits_drawtype_4() -> None:
    visual = LinkVisual(label_text="VPN: office-net", style="dashed")
    payload = ZabbixSysmapRenderer._link_payload("1", "2", visual)
    assert payload.get("drawtype") == 4


def test_solid_style_omits_drawtype() -> None:
    visual = LinkVisual(label_text="x", style="solid")
    payload = ZabbixSysmapRenderer._link_payload("1", "2", visual)
    assert "drawtype" not in payload


def test_dashed_payload_keeps_label_and_endpoints() -> None:
    visual = LinkVisual(label_text="VPN", style="dashed")
    payload = ZabbixSysmapRenderer._link_payload("src", "tgt", visual)
    assert payload["selementid1"] == "src"
    assert payload["selementid2"] == "tgt"
    assert payload["label"] == "VPN"
