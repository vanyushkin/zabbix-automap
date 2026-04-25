# tests/integration/conftest.py
from __future__ import annotations

import os
from collections.abc import Generator

import pytest
from zabbix_utils import ZabbixAPI  # type: ignore[import-untyped]

from zabbix_automap.config.schema import (
    AppConfig,
    ConnectivityConfig,
    GroupingConfig,
    GroupingLevel,
    MapConfig,
    ZabbixConfig,
)


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "integration: requires Zabbix instance")


@pytest.fixture(scope="session")
def zabbix_url() -> str:
    url = os.environ.get("ZABBIX_URL")
    if not url:
        pytest.skip("ZABBIX_URL not set")
    return url


@pytest.fixture(scope="session")
def zabbix_token(zabbix_url: str) -> str:
    token = os.environ.get("ZABBIX_TOKEN")
    if not token:
        pytest.skip("ZABBIX_TOKEN not set")
    return token


@pytest.fixture(scope="session")
def zapi(zabbix_url: str, zabbix_token: str) -> Generator[ZabbixAPI, None, None]:
    api = ZabbixAPI(url=zabbix_url)
    api.login(token=zabbix_token)
    yield api
    api.logout()


@pytest.fixture
def app_config(zabbix_url: str, zabbix_token: str) -> AppConfig:
    return AppConfig(
        zabbix=ZabbixConfig(url=zabbix_url, api_token=zabbix_token),
        grouping=GroupingConfig(
            strategy="inventory",
            levels=[
                GroupingLevel(inventory_field="location"),
                GroupingLevel(inventory_field="site_city"),
            ],
        ),
        connectivity=ConnectivityConfig(internet_node=True, gateway_group="Routers"),
        map=MapConfig(
            name_prefix="test-automap",
            root_name="Test Overview",
            global_map_name="Test Global",
        ),
    )
