from __future__ import annotations

from unittest.mock import MagicMock

from zabbix_automap.generator.host_writer import MonitoringHostWriter
from zabbix_automap.generator.zabbix_host_writer import ZabbixHostWriter


def test_zabbix_host_writer_satisfies_protocol() -> None:
    zapi = MagicMock()
    writer = ZabbixHostWriter(zapi=zapi)
    assert isinstance(writer, MonitoringHostWriter)


def test_protocol_accepts_duck_typed_impl() -> None:
    """Custom writer that implements the Protocol's interface satisfies it."""

    class CustomWriter:
        def ensure_group(self, name: str) -> str:
            del name
            return "g1"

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
        ) -> str:
            del hostname, visible_name, group_ids, inventory, macros
            del tag_prefix, ip, template_ids
            return "h1"

    assert isinstance(CustomWriter(), MonitoringHostWriter)


def test_zabbix_host_writer_ensure_group_returns_existing() -> None:
    zapi = MagicMock()
    zapi.hostgroup.get.return_value = [{"groupid": "42"}]
    writer = ZabbixHostWriter(zapi=zapi)

    gid = writer.ensure_group("Existing Group")

    assert gid == "42"
    zapi.hostgroup.get.assert_called_once_with(
        filter={"name": "Existing Group"}, output=["groupid"]
    )
    zapi.hostgroup.create.assert_not_called()


def test_zabbix_host_writer_ensure_group_creates_when_missing() -> None:
    zapi = MagicMock()
    zapi.hostgroup.get.return_value = []
    zapi.hostgroup.create.return_value = {"groupids": ["77"]}
    writer = ZabbixHostWriter(zapi=zapi)

    gid = writer.ensure_group("New Group")

    assert gid == "77"
    zapi.hostgroup.create.assert_called_once_with({"name": "New Group"})


def test_zabbix_host_writer_create_host_passes_full_payload() -> None:
    zapi = MagicMock()
    zapi.host.create.return_value = {"hostids": ["123"]}
    writer = ZabbixHostWriter(zapi=zapi)

    hostid = writer.create_host(
        hostname="router-mos-00",
        visible_name="Router Moscow 00",
        group_ids=["1", "2"],
        inventory={"location": "MSK"},
        macros={"{$AUTOMAP_PEER}": "spb"},
        tag_prefix="automap-test",
        ip="10.0.0.1",
        template_ids=["555"],
    )

    assert hostid == "123"
    zapi.host.create.assert_called_once()
    kwargs = zapi.host.create.call_args.kwargs
    assert kwargs["host"] == "router-mos-00"
    assert kwargs["name"] == "Router Moscow 00"
    assert kwargs["groups"] == [{"groupid": "1"}, {"groupid": "2"}]
    assert kwargs["interfaces"][0]["ip"] == "10.0.0.1"
    assert kwargs["inventory_mode"] == 1
    assert kwargs["inventory"] == {"location": "MSK"}
    assert kwargs["macros"] == [{"macro": "{$AUTOMAP_PEER}", "value": "spb"}]
    assert kwargs["tags"] == [{"tag": "automap-test", "value": "true"}]
    assert kwargs["templates"] == [{"templateid": "555"}]


def test_zabbix_host_writer_create_host_omits_templates_when_empty() -> None:
    zapi = MagicMock()
    zapi.host.create.return_value = {"hostids": ["9"]}
    writer = ZabbixHostWriter(zapi=zapi)

    writer.create_host(
        hostname="h",
        visible_name="H",
        group_ids=["1"],
        inventory={},
        macros={},
        tag_prefix="t",
        ip="127.0.0.1",
        template_ids=[],
    )

    kwargs = zapi.host.create.call_args.kwargs
    assert "templates" not in kwargs


def test_zabbix_host_writer_translates_tags_dict_to_zabbix_list() -> None:
    """Tags dict {key: [v1, v2]} is flattened to Zabbix list-of-objects."""
    zapi = MagicMock()
    zapi.host.create.return_value = {"hostids": ["1"]}
    writer = ZabbixHostWriter(zapi=zapi)

    writer.create_host(
        hostname="h",
        visible_name="H",
        group_ids=["1"],
        inventory={},
        macros={},
        tag_prefix="automap-test",
        ip="127.0.0.1",
        template_ids=[],
        tags={
            "automap.primitive": ["router"],
            "client": ["acme"],
        },
    )

    kwargs = zapi.host.create.call_args.kwargs
    assert kwargs["tags"] == [
        {"tag": "automap-test", "value": "true"},
        {"tag": "automap.primitive", "value": "router"},
        {"tag": "client", "value": "acme"},
    ]


def test_zabbix_host_writer_emits_one_row_per_tag_value() -> None:
    """Multiple values per tag yield separate Zabbix tag rows."""
    zapi = MagicMock()
    zapi.host.create.return_value = {"hostids": ["1"]}
    writer = ZabbixHostWriter(zapi=zapi)

    writer.create_host(
        hostname="h",
        visible_name="H",
        group_ids=["1"],
        inventory={},
        macros={},
        tag_prefix="prefix",
        ip="127.0.0.1",
        template_ids=[],
        tags={"role": ["edge", "core"]},
    )

    kwargs = zapi.host.create.call_args.kwargs
    assert kwargs["tags"] == [
        {"tag": "prefix", "value": "true"},
        {"tag": "role", "value": "edge"},
        {"tag": "role", "value": "core"},
    ]


def test_zabbix_host_writer_tags_default_none_keeps_only_prefix() -> None:
    """Calling without tags=... keeps the legacy single-prefix payload."""
    zapi = MagicMock()
    zapi.host.create.return_value = {"hostids": ["1"]}
    writer = ZabbixHostWriter(zapi=zapi)

    writer.create_host(
        hostname="h",
        visible_name="H",
        group_ids=["1"],
        inventory={},
        macros={},
        tag_prefix="automap-test",
        ip="127.0.0.1",
        template_ids=[],
    )

    kwargs = zapi.host.create.call_args.kwargs
    assert kwargs["tags"] == [{"tag": "automap-test", "value": "true"}]
