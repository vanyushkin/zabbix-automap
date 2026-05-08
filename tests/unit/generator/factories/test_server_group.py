from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from zabbix_automap.contracts import (
    HypervisorClusterPrimitive,
    ServerGroupPrimitive,
)
from zabbix_automap.generator.factories import ServerGroupFactory
from zabbix_automap.generator.factories.base import (
    CreatedHost,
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


def test_server_group_factory_satisfies_protocol() -> None:
    assert isinstance(ServerGroupFactory(), PrimitiveFactory)


def test_server_group_factory_primitive_type_is_server_group_primitive() -> None:
    assert ServerGroupFactory.primitive_type is ServerGroupPrimitive


def test_server_group_factory_creates_count_hosts() -> None:
    ctx, writer = _ctx()
    primitive = ServerGroupPrimitive(count=3)

    ServerGroupFactory().generate(ctx, primitive)

    assert len(writer.create_calls) == 3


def test_server_group_factory_hostname_pattern_default_role() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = ServerGroupPrimitive(count=3)

    ServerGroupFactory().generate(ctx, primitive)

    hostnames = [c["hostname"] for c in writer.create_calls]
    assert hostnames == ["server-mos-00", "server-mos-01", "server-mos-02"]


def test_server_group_factory_visible_name_matches_hostname() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = ServerGroupPrimitive(count=2)

    ServerGroupFactory().generate(ctx, primitive)

    for call in writer.create_calls:
        assert call["visible_name"] == call["hostname"]


def test_server_group_factory_custom_role_in_hostname() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = ServerGroupPrimitive(count=2, role="db")

    ServerGroupFactory().generate(ctx, primitive)

    hostnames = [c["hostname"] for c in writer.create_calls]
    assert hostnames == ["db-mos-00", "db-mos-01"]


def test_server_group_factory_inventory_type_matches_role() -> None:
    ctx, writer = _ctx(city="Moscow")
    # Use addressing="private" so host_networks is the RFC-1918 subnet (not TEST-NET-3)
    primitive = ServerGroupPrimitive(count=1, role="db", addressing="private")

    ServerGroupFactory().generate(ctx, primitive)

    inv = writer.create_calls[0]["inventory"]
    assert inv["type"] == "db"
    assert inv["location"] == "Russia"
    assert inv["site_city"] == "Moscow"
    assert inv["host_networks"] == "10.99.99.0/24"


def test_server_group_factory_default_role_is_server() -> None:
    ctx, writer = _ctx()
    primitive = ServerGroupPrimitive(count=1)

    ServerGroupFactory().generate(ctx, primitive)

    assert writer.create_calls[0]["inventory"]["type"] == "server"


def test_server_group_factory_link_if_macro_is_eth0() -> None:
    ctx, writer = _ctx()
    # Use addressing="private" so only {$LINK_IF} is set (no {$AUTOMAP_PUBLIC_IF})
    primitive = ServerGroupPrimitive(count=2, addressing="private")

    ServerGroupFactory().generate(ctx, primitive)

    for call in writer.create_calls:
        assert call["macros"] == {"{$LINK_IF}": "eth0", "{$AUTOMAP_HOST_IF}": "eth0"}


def test_server_group_factory_stamps_automap_primitive_tag() -> None:
    ctx, writer = _ctx()
    primitive = ServerGroupPrimitive(count=2)

    ServerGroupFactory().generate(ctx, primitive)

    for call in writer.create_calls:
        tags = call["tags"]
        assert tags is not None
        assert tags["automap.primitive"] == ["server"]


def test_server_group_factory_consistent_group_id_across_hosts() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = ServerGroupPrimitive(count=3, role="server")

    ServerGroupFactory().generate(ctx, primitive)

    group_ids = [c["tags"]["automap.group_id"] for c in writer.create_calls]
    assert group_ids == [["server-Moscow"]] * 3


def test_server_group_factory_different_primitives_get_different_group_ids() -> None:
    ctx, writer = _ctx(city="Moscow")
    factory = ServerGroupFactory()

    factory.generate(ctx, ServerGroupPrimitive(count=1, role="server"))
    factory.generate(ctx, ServerGroupPrimitive(count=1, role="db"))

    g1 = writer.create_calls[0]["tags"]["automap.group_id"]
    g2 = writer.create_calls[1]["tags"]["automap.group_id"]
    assert g1 != g2
    assert g1 == ["server-Moscow"]
    assert g2 == ["db-Moscow"]


def test_server_group_factory_adds_client_tag_when_set() -> None:
    ctx, writer = _ctx(client="acme")
    primitive = ServerGroupPrimitive(count=2)

    ServerGroupFactory().generate(ctx, primitive)

    for call in writer.create_calls:
        assert call["tags"]["client"] == ["acme"]


def test_server_group_factory_omits_client_tag_when_none() -> None:
    ctx, writer = _ctx(client=None)
    primitive = ServerGroupPrimitive(count=2)

    ServerGroupFactory().generate(ctx, primitive)

    for call in writer.create_calls:
        assert "client" not in call["tags"]


def test_server_group_factory_uses_servers_group() -> None:
    ctx, writer = _ctx()
    primitive = ServerGroupPrimitive(count=2)

    ServerGroupFactory().generate(ctx, primitive)

    assert writer.group_calls == ["Servers"]
    for call in writer.create_calls:
        assert call["group_ids"] == ["group:Servers"]


def test_server_group_factory_passes_tag_prefix_through() -> None:
    ctx, writer = _ctx()
    primitive = ServerGroupPrimitive(count=1)

    ServerGroupFactory().generate(ctx, primitive)

    assert writer.create_calls[0]["tag_prefix"] == "automap-test"


def test_server_group_factory_uses_private_subnet_ip() -> None:
    ctx, writer = _ctx()
    # Explicitly request private addressing to get RFC-1918 IPs
    primitive = ServerGroupPrimitive(count=3, addressing="private")

    ServerGroupFactory().generate(ctx, primitive)

    ips = [c["ip"] for c in writer.create_calls]
    assert ips == ["10.99.99.1", "10.99.99.2", "10.99.99.3"]


def test_server_group_factory_template_ids_empty() -> None:
    ctx, writer = _ctx()
    primitive = ServerGroupPrimitive(count=2)

    ServerGroupFactory().generate(ctx, primitive)

    for call in writer.create_calls:
        assert call["template_ids"] == []


def test_server_group_factory_returns_count_created_host_instances() -> None:
    ctx, _ = _ctx(city="Moscow")
    primitive = ServerGroupPrimitive(count=3)

    result = ServerGroupFactory().generate(ctx, primitive)

    assert len(result) == 3
    assert all(isinstance(h, CreatedHost) for h in result)
    assert [h.technical_name for h in result] == [
        "server-mos-00",
        "server-mos-01",
        "server-mos-02",
    ]


def test_server_group_factory_count_zero_returns_empty_list() -> None:
    ctx, writer = _ctx()
    primitive = ServerGroupPrimitive(count=0)

    result = ServerGroupFactory().generate(ctx, primitive)

    assert result == []
    assert writer.create_calls == []


def test_server_group_factory_rejects_wrong_primitive_type() -> None:
    ctx, _ = _ctx()
    wrong = HypervisorClusterPrimitive()

    with pytest.raises(TypeError, match="ServerGroupPrimitive"):
        ServerGroupFactory().generate(ctx, wrong)


def test_server_group_factory_registered_in_factories_dict() -> None:
    from zabbix_automap.generator.factories import FACTORIES

    assert FACTORIES["server_group"] is ServerGroupFactory


def test_server_group_default_public_uses_test_net_3() -> None:
    ctx, writer = _ctx()
    p = ServerGroupPrimitive(count=3, role="app")
    ServerGroupFactory().generate(ctx, p)
    ips = [c["ip"] for c in writer.create_calls]
    assert all(ip.startswith("203.0.113.") for ip in ips)


def test_server_group_addressing_private_uses_legacy() -> None:
    ctx, writer = _ctx()
    p = ServerGroupPrimitive(count=2, role="rack", addressing="private")
    ServerGroupFactory().generate(ctx, p)
    ips = [c["ip"] for c in writer.create_calls]
    assert ips == ["10.99.99.1", "10.99.99.2"]


def test_server_group_addressing_tagged_on_each_host() -> None:
    ctx, writer = _ctx()
    p = ServerGroupPrimitive(count=1, role="app", addressing="public")
    ServerGroupFactory().generate(ctx, p)
    tags = writer.create_calls[0]["tags"]
    assert tags["automap.addressing"] == ["public"]


def test_server_group_vpn_localnet_tag_set_when_present() -> None:
    ctx, writer = _ctx()
    p = ServerGroupPrimitive(count=1, role="app", addressing="public", vpn_localnet="10.0.0.0/24")
    ServerGroupFactory().generate(ctx, p)
    tags = writer.create_calls[0]["tags"]
    assert tags["automap.vpn_localnet"] == ["10.0.0.0/24"]


def test_server_group_vpn_localnet_tag_absent_when_unset() -> None:
    ctx, writer = _ctx()
    p = ServerGroupPrimitive(count=1, role="app")
    ServerGroupFactory().generate(ctx, p)
    tags = writer.create_calls[0]["tags"]
    assert "automap.vpn_localnet" not in tags


def test_server_group_public_inventory_advertises_test_net_3_subnet() -> None:
    ctx, writer = _ctx()
    p = ServerGroupPrimitive(count=1, role="app", addressing="public")
    ServerGroupFactory().generate(ctx, p)
    inv = writer.create_calls[0]["inventory"]
    assert inv["host_networks"] == "203.0.113.0/24"


def test_server_group_private_inventory_advertises_rfc1918_subnet() -> None:
    ctx, writer = _ctx()
    p = ServerGroupPrimitive(count=1, role="app", addressing="private")
    ServerGroupFactory().generate(ctx, p)
    inv = writer.create_calls[0]["inventory"]
    assert inv["host_networks"] == "10.99.99.0/24"


def test_vpn_server_carries_automap_vpn_ip_tag() -> None:
    """Servers in a vpn_localnet'd server_group get a deterministic IP tag
    inside the VPN segment."""
    from unittest.mock import MagicMock

    from zabbix_automap.contracts import ServerGroupPrimitive
    from zabbix_automap.generator.factories.base import GeneratorContext
    from zabbix_automap.generator.factories.server_group import ServerGroupFactory

    writer = MagicMock()
    writer.ensure_group.return_value = "1"
    writer.create_host.side_effect = [str(i) for i in range(1, 100)]

    ctx = GeneratorContext(
        writer=writer,
        location="L",
        city="C",
        client="t",
        tag_prefix="x",
    )
    primitive = ServerGroupPrimitive(
        count=2,
        role="server",
        addressing="public",
        vpn_localnet="10.0.0.0/24",
    )

    ServerGroupFactory().generate(ctx, primitive)

    calls = writer.create_host.call_args_list
    tags_per_host = [c.kwargs["tags"] for c in calls]
    # First server -> 10.0.0.50, second -> 10.0.0.51 (allocator offset = 50).
    assert tags_per_host[0]["automap.vpn_ip"] == ["10.0.0.50"]
    assert tags_per_host[1]["automap.vpn_ip"] == ["10.0.0.51"]


def test_non_vpn_server_does_not_get_vpn_ip_tag() -> None:
    """Servers without vpn_localnet have no automap.vpn_ip tag."""
    from unittest.mock import MagicMock

    from zabbix_automap.contracts import ServerGroupPrimitive
    from zabbix_automap.generator.factories.base import GeneratorContext
    from zabbix_automap.generator.factories.server_group import ServerGroupFactory

    writer = MagicMock()
    writer.ensure_group.return_value = "1"
    writer.create_host.return_value = "10"

    ctx = GeneratorContext(
        writer=writer,
        location="L",
        city="C",
        client="t",
        tag_prefix="x",
    )
    primitive = ServerGroupPrimitive(count=1, role="server", addressing="public")

    ServerGroupFactory().generate(ctx, primitive)

    tags = writer.create_host.call_args.kwargs["tags"]
    assert "automap.vpn_ip" not in tags
