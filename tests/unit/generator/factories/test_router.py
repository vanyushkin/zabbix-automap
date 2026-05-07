from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from zabbix_automap.contracts import (
    HypervisorClusterPrimitive,
    RouterPrimitive,
)
from zabbix_automap.generator.factories import RouterFactory
from zabbix_automap.generator.factories.base import (
    GeneratorContext,
    PrimitiveFactory,
)


@dataclass
class _RecordingWriter:
    """Stub MonitoringHostWriter that records every call for assertions."""

    create_calls: list[dict[str, Any]] = field(default_factory=list)
    group_calls: list[str] = field(default_factory=list)

    def ensure_group(self, name: str) -> str:
        self.group_calls.append(name)
        return f"group:{name}"

    def create_host(
        self,
        *,
        hostname: str,
        visible_name: str,
        group_ids: list[str],
        inventory: dict[str, str],
        macros: dict[str, str],
        tag_prefix: str,
        ip: str,
        template_ids: list[str],
        tags: dict[str, list[str]] | None = None,
    ) -> str:
        self.create_calls.append(
            {
                "hostname": hostname,
                "visible_name": visible_name,
                "group_ids": group_ids,
                "inventory": inventory,
                "macros": macros,
                "tag_prefix": tag_prefix,
                "ip": ip,
                "template_ids": template_ids,
                "tags": tags,
            }
        )
        return f"host:{len(self.create_calls)}"


def _ctx(
    client: str | None = None, city: str = "Moscow"
) -> tuple[GeneratorContext, _RecordingWriter]:
    writer = _RecordingWriter()
    ctx = GeneratorContext(
        writer=writer,
        location="Russia",
        city=city,
        client=client,
        tag_prefix="automap-test",
    )
    return ctx, writer


def test_router_factory_satisfies_protocol() -> None:
    assert isinstance(RouterFactory(), PrimitiveFactory)


def test_router_factory_primitive_type_is_router_primitive() -> None:
    assert RouterFactory.primitive_type is RouterPrimitive


def test_router_factory_creates_host_with_city_prefixed_name() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = RouterPrimitive(index=0)

    RouterFactory().generate(ctx, primitive)

    assert writer.create_calls[0]["hostname"] == "router-mos-00"
    assert writer.create_calls[0]["visible_name"] == "router-mos-00"


def test_router_factory_uses_index_in_hostname() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = RouterPrimitive(index=2)

    RouterFactory().generate(ctx, primitive)

    assert writer.create_calls[0]["hostname"] == "router-mos-02"


def test_router_factory_inventory_has_router_fields() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = RouterPrimitive(index=0, networks=["10.0.0.0/24", "10.0.1.0/24"])

    RouterFactory().generate(ctx, primitive)

    inv = writer.create_calls[0]["inventory"]
    assert inv["type"] == "router"
    assert inv["location"] == "Russia"
    assert inv["site_city"] == "Moscow"
    assert inv["host_networks"] == "10.0.0.0/24,10.0.1.0/24"


def test_router_factory_linux_macros() -> None:
    ctx, writer = _ctx()
    primitive = RouterPrimitive(os_type="linux")

    RouterFactory().generate(ctx, primitive)

    macros = writer.create_calls[0]["macros"]
    assert macros["{$LINK_IF}"] == "eth0"
    assert macros["{$LINK_LAN_IF}"] == "eth1"


def test_router_factory_snmp_macros() -> None:
    ctx, writer = _ctx()
    primitive = RouterPrimitive(os_type="snmp")

    RouterFactory().generate(ctx, primitive)

    macros = writer.create_calls[0]["macros"]
    assert macros["{$LINK_IF}"] == "ether1"
    assert macros["{$LINK_LAN_IF}"] == "ether2"


def test_router_factory_peer_macros_use_indexed_keys() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = RouterPrimitive(
        peer_cities=["Saint-Petersburg", "Yekaterinburg", "Novosibirsk"],
    )

    RouterFactory().generate(ctx, primitive)

    macros = writer.create_calls[0]["macros"]
    assert macros["{$AUTOMAP_PEER}"] == "router-sai-00"
    assert macros["{$AUTOMAP_PEER_2}"] == "router-yek-00"
    assert macros["{$AUTOMAP_PEER_3}"] == "router-nov-00"


def test_router_factory_stamps_automap_primitive_tag() -> None:
    ctx, writer = _ctx(client=None)
    primitive = RouterPrimitive()

    RouterFactory().generate(ctx, primitive)

    tags = writer.create_calls[0]["tags"]
    assert tags is not None
    assert tags["automap.primitive"] == ["router"]


def test_router_factory_adds_client_tag_when_set() -> None:
    ctx, writer = _ctx(client="acme")
    primitive = RouterPrimitive()

    RouterFactory().generate(ctx, primitive)

    tags = writer.create_calls[0]["tags"]
    assert tags is not None
    assert tags["client"] == ["acme"]


def test_router_factory_omits_client_tag_when_none() -> None:
    ctx, writer = _ctx(client=None)
    primitive = RouterPrimitive()

    RouterFactory().generate(ctx, primitive)

    tags = writer.create_calls[0]["tags"]
    assert tags is not None
    assert "client" not in tags


def test_router_factory_uses_routers_group() -> None:
    ctx, writer = _ctx()
    primitive = RouterPrimitive()

    RouterFactory().generate(ctx, primitive)

    assert writer.group_calls == ["Routers"]
    assert writer.create_calls[0]["group_ids"] == ["group:Routers"]


def test_router_factory_passes_tag_prefix_through() -> None:
    ctx, writer = _ctx()
    primitive = RouterPrimitive()

    RouterFactory().generate(ctx, primitive)

    assert writer.create_calls[0]["tag_prefix"] == "automap-test"


def test_router_factory_returns_created_host_with_hostname() -> None:
    ctx, _writer = _ctx(city="Moscow")
    primitive = RouterPrimitive(index=0)

    result = RouterFactory().generate(ctx, primitive)

    assert len(result) == 1
    assert result[0].technical_name == "router-mos-00"
    assert result[0].host_id == "host:1"


def test_router_factory_uses_rfc5737_placeholder_ip() -> None:
    ctx, writer = _ctx()
    primitive = RouterPrimitive(index=0)

    RouterFactory().generate(ctx, primitive)
    assert writer.create_calls[0]["ip"] == "203.0.113.1"

    primitive2 = RouterPrimitive(index=4)
    RouterFactory().generate(ctx, primitive2)
    assert writer.create_calls[1]["ip"] == "203.0.113.5"


def test_router_factory_template_ids_empty() -> None:
    ctx, writer = _ctx()
    primitive = RouterPrimitive()

    RouterFactory().generate(ctx, primitive)

    assert writer.create_calls[0]["template_ids"] == []


def test_router_factory_rejects_wrong_primitive_type() -> None:
    ctx, _ = _ctx()
    wrong = HypervisorClusterPrimitive()

    with pytest.raises(TypeError, match="RouterPrimitive"):
        RouterFactory().generate(ctx, wrong)


def test_router_factory_registered_in_factories_dict() -> None:
    from zabbix_automap.generator.factories import FACTORIES

    assert FACTORIES["router"] is RouterFactory
