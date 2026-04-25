# tests/integration/test_generator.py
from __future__ import annotations

from collections.abc import Generator

import pytest
from zabbix_utils import ZabbixAPI  # type: ignore[import-untyped]

from zabbix_automap.generator.cleanup import cleanup_generated
from zabbix_automap.generator.factory import ZabbixFactory
from zabbix_automap.generator.metadata import HostMetadataGenerator
from zabbix_automap.generator.presets.flat import FlatPreset

TAG = "test-automap-generated"


@pytest.fixture(autouse=True)
def cleanup_after(zapi: ZabbixAPI) -> Generator[None, None, None]:
    yield
    cleanup_generated(zapi, TAG, "test-automap")


def test_flat_preset_creates_hosts(zapi: ZabbixAPI) -> None:
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=42)
    preset = FlatPreset(factory, gen)
    hostids = preset.generate(5, TAG)
    assert len(hostids) == 5

    hosts: list[dict[str, str]] = zapi.host.get(
        tags=[{"tag": TAG, "value": "true", "operator": 0}],
        output=["hostid"],
    )
    assert len(hosts) == 5


def test_cleanup_removes_hosts(zapi: ZabbixAPI) -> None:
    factory = ZabbixFactory(zapi)
    gen = HostMetadataGenerator(seed=1)
    FlatPreset(factory, gen).generate(3, TAG)

    cleanup_generated(zapi, TAG, "test-automap")

    hosts: list[dict[str, str]] = zapi.host.get(
        tags=[{"tag": TAG, "value": "true", "operator": 0}],
        output=["hostid"],
    )
    assert len(hosts) == 0
