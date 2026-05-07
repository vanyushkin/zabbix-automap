from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from zabbix_automap.contracts.facts import HostInterface, HostItem, RawHostFacts


class TestHostInterface:
    def test_construction_with_required_fields(self) -> None:
        iface = HostInterface(name="agent", ip="10.0.0.1", is_main=True)
        assert iface.name == "agent"
        assert iface.ip == "10.0.0.1"
        assert iface.is_main is True

    def test_frozen(self) -> None:
        iface = HostInterface(name="agent", ip="10.0.0.1", is_main=True)
        with pytest.raises(FrozenInstanceError):
            type(iface).__setattr__(iface, "ip", "10.0.0.2")


class TestHostItem:
    def test_construction(self) -> None:
        item = HostItem(item_id="123", key="net.if.in[eth0]", units="bps")
        assert item.item_id == "123"
        assert item.key == "net.if.in[eth0]"
        assert item.units == "bps"

    def test_frozen(self) -> None:
        item = HostItem(item_id="1", key="k", units="")
        with pytest.raises(FrozenInstanceError):
            type(item).__setattr__(item, "key", "other")


class TestRawHostFacts:
    def test_construction_with_all_fields(self) -> None:
        facts = RawHostFacts(
            source="zabbix",
            host_id="42",
            technical_name="host-mos-01",
            display_name="host-mos-01",
            interfaces=[HostInterface(name="agent", ip="10.0.0.1", is_main=True)],
            inventory={"site_city": "Moscow"},
            tags={"role": ["router"], "client": ["acme", "globex"]},
            macros={"{$LINK_IF}": "eth0"},
            groups=["Routers"],
            items=[],
        )
        assert facts.source == "zabbix"
        assert facts.tags["client"] == ["acme", "globex"]
        assert facts.items == []

    def test_minimal_construction_uses_defaults(self) -> None:
        facts = RawHostFacts(
            source="zabbix",
            host_id="1",
            technical_name="host",
            display_name="host",
        )
        assert facts.interfaces == []
        assert facts.inventory == {}
        assert facts.tags == {}
        assert facts.macros == {}
        assert facts.groups == []
        assert facts.items == []

    def test_tags_multi_valued(self) -> None:
        facts = RawHostFacts(
            source="zabbix",
            host_id="1",
            technical_name="h",
            display_name="h",
            tags={"client": ["a", "b", "c"]},
        )
        assert facts.tags["client"] == ["a", "b", "c"]
