from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Generator
from pathlib import Path

import pytest
from zabbix_utils import ZabbixAPI

from zabbix_automap.config.schema import (
    AppConfig,
    CityConfig,
    ConnectivityConfig,
    GeneratorConfig,
    GroupingConfig,
    GroupingLevel,
    HypervisorBlockConfig,
    MapConfig,
    RouterBlockConfig,
    ServerGroupConfig,
    ZabbixConfig,
)

_PROJECT_ROOT = Path(__file__).parents[2]
_COMPOSE_FILE = str(_PROJECT_ROOT / "docker-compose.test.yml")
_READY_TIMEOUT = 300

ZABBIX_URL = os.getenv("ZABBIX_URL", "http://localhost:8080")
ZABBIX_USER = os.getenv("ZABBIX_USER", "Admin")
ZABBIX_PASSWORD = os.getenv("ZABBIX_PASSWORD", "zabbix")
ZABBIX_TOKEN = os.getenv("ZABBIX_TOKEN")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "integration: requires Zabbix instance")


def _wait_until_ready(url: str, timeout: int) -> None:
    """Poll Zabbix API until apiinfo.version returns a result (proves DB is up)."""
    payload = json.dumps({"jsonrpc": "2.0", "method": "apiinfo.version", "id": 1, "params": {}})
    data = payload.encode()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            req = urllib.request.Request(
                url, data=data, headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                body: object = json.loads(resp.read())
                if isinstance(body, dict) and "result" in body:
                    return
        except Exception:
            pass
        time.sleep(2)
    raise RuntimeError(f"Zabbix not ready after {timeout}s at {url}")


@pytest.fixture(scope="session", autouse=True)
def zabbix_stack() -> Generator[None, None, None]:
    subprocess.run(["docker", "compose", "-f", _COMPOSE_FILE, "up", "-d"], check=True)
    try:
        _wait_until_ready(f"{ZABBIX_URL}/api_jsonrpc.php", _READY_TIMEOUT)
        yield
    finally:
        subprocess.run(["docker", "compose", "-f", _COMPOSE_FILE, "down", "-v"], check=True)


@pytest.fixture(scope="session")
def zapi(zabbix_stack: None) -> Generator[ZabbixAPI, None, None]:
    api = ZabbixAPI(url=ZABBIX_URL)
    if ZABBIX_TOKEN:
        api.login(token=ZABBIX_TOKEN)
    else:
        api.login(user=ZABBIX_USER, password=ZABBIX_PASSWORD)
    yield api
    api.logout()


@pytest.fixture(scope="session")
def app_config() -> AppConfig:
    zabbix_cfg = (
        ZabbixConfig(url=ZABBIX_URL, api_token=ZABBIX_TOKEN)
        if ZABBIX_TOKEN
        else ZabbixConfig(url=ZABBIX_URL, user=ZABBIX_USER, password=ZABBIX_PASSWORD)
    )
    return AppConfig(
        zabbix=zabbix_cfg,
        grouping=GroupingConfig(
            strategy="inventory",
            levels=[
                GroupingLevel(inventory_field="location"),
                GroupingLevel(inventory_field="site_city"),
                GroupingLevel(inventory_field="tag", fallback_to_parent=True),
                GroupingLevel(inventory_field="alias", fallback_to_parent=True),
            ],
        ),
        connectivity=ConnectivityConfig(internet_node=True, gateway_group="Routers"),
        map=MapConfig(
            name_prefix="test-automap",
            root_name="Test Overview",
            auto_size=True,
            global_map_name="Test Global",
        ),
        generator=GeneratorConfig(
            seed=42,
            topology=[
                CityConfig(
                    location="Russia",
                    city="Moscow",
                    blocks=[
                        RouterBlockConfig(peer_cities=["Paris"], os_type="snmp"),
                        HypervisorBlockConfig(mode="large", vms_per_subnet=3),
                    ],
                ),
                CityConfig(
                    location="Russia",
                    city="SPb",
                    blocks=[
                        RouterBlockConfig(peer_cities=["Paris"]),
                        ServerGroupConfig(count=5),
                    ],
                ),
                CityConfig(
                    location="Germany",
                    city="Frankfurt",
                    blocks=[
                        RouterBlockConfig(peer_cities=["Paris"]),
                        HypervisorBlockConfig(mode="small", vms_per_subnet=3),
                        ServerGroupConfig(count=3),
                    ],
                ),
                CityConfig(
                    location="France",
                    city="Paris",
                    blocks=[
                        RouterBlockConfig(peer_cities=["Moscow", "SPb", "Frankfurt"]),
                        ServerGroupConfig(count=2),
                    ],
                ),
            ],
        ),
    )
