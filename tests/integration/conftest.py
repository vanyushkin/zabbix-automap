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

from zabbix_automap.config.app import (
    AppConfig,
    OutputConfig,
    RendererConfig,
    RulesConfig,
    SourceConfig,
    TopologyRuleConfig,
)
from zabbix_automap.config.enrichment import (
    EnrichmentConfig,
    HostGroupSourceConfig,
    InventoryFieldSourceConfig,
    ResolverConfig,
    TagNamespaceSourceConfig,
)
from zabbix_automap.config.topology_spec import (
    CitySpec,
    ClientSpec,
    TopologySpec,
)
from zabbix_automap.contracts import HypervisorClusterPrimitive, RouterPrimitive

_PROJECT_ROOT = Path(__file__).parents[2]
_COMPOSE_FILE = str(_PROJECT_ROOT / "docker-compose.test.yml")
_COMPOSE_PROJECT = "zabbix-automap-tests"
_READY_TIMEOUT = 300

ZABBIX_URL = os.getenv("ZABBIX_URL", "http://localhost:8081")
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
        except (OSError, json.JSONDecodeError, ValueError):
            # OSError covers urllib's URLError/timeouts; JSON errors mean the
            # service is up but the API isn't ready yet. Retry until deadline.
            pass
        time.sleep(2)
    raise RuntimeError(f"Zabbix not ready after {timeout}s at {url}")


@pytest.fixture(scope="session")
def zabbix_stack() -> Generator[None, None, None]:
    """Bring up the Docker Zabbix stack for the test session.

    Opt-in (no longer ``autouse``): only tests that actually require Zabbix
    request this fixture (directly or transitively via ``zapi``). Hermetic
    integration tests — e.g. ``test_visual_smoke.py``, which uses
    ``FakeMonitoringSource`` + ``CapturingMapRenderer`` — never trigger
    Docker.
    """
    subprocess.run(
        ["docker", "compose", "-p", _COMPOSE_PROJECT, "-f", _COMPOSE_FILE, "up", "-d"],
        check=True,
    )
    try:
        _wait_until_ready(f"{ZABBIX_URL}/api_jsonrpc.php", _READY_TIMEOUT)
        yield
    finally:
        subprocess.run(
            ["docker", "compose", "-p", _COMPOSE_PROJECT, "-f", _COMPOSE_FILE, "down", "-v"],
            check=True,
        )


@pytest.fixture(scope="session")
def zapi(zabbix_stack: None) -> Generator[ZabbixAPI, None, None]:
    del zabbix_stack  # explicit ordering dependency on the stack fixture
    api = ZabbixAPI(url=ZABBIX_URL)
    if ZABBIX_TOKEN:
        api.login(token=ZABBIX_TOKEN)
    else:
        api.login(user=ZABBIX_USER, password=ZABBIX_PASSWORD)
    yield api
    api.logout()


@pytest.fixture(scope="session")
def app_config() -> AppConfig:
    """Build the new AppConfig in code (mirrors the YAML deserialization).

    Auth chooses token over user/password when ZABBIX_TOKEN is set.
    The topology spec uses two clients across Moscow and Frankfurt to
    exercise the multi-tenant path.
    """
    source_cfg = (
        SourceConfig(type="zabbix", url=ZABBIX_URL, api_token=ZABBIX_TOKEN)
        if ZABBIX_TOKEN
        else SourceConfig(type="zabbix", url=ZABBIX_URL, user=ZABBIX_USER, password=ZABBIX_PASSWORD)
    )
    return AppConfig(
        source=source_cfg,
        renderer=RendererConfig(
            type="zabbix_sysmap",
            automap_name_prefix="test-automap-",
            automap_description_marker="[automap-managed-test]",
        ),
        enrichment=EnrichmentConfig(
            resolvers={
                "location": ResolverConfig(
                    sources=[InventoryFieldSourceConfig(field="location")],
                ),
                "city": ResolverConfig(
                    sources=[InventoryFieldSourceConfig(field="site_city")],
                ),
                "role": ResolverConfig(
                    sources=[
                        InventoryFieldSourceConfig(field="type"),
                        HostGroupSourceConfig(
                            map={"Routers": "router", "Hypervisors": "hypervisor"},
                        ),
                    ],
                ),
                "clients": ResolverConfig(
                    sources=[TagNamespaceSourceConfig(tag="client")],
                    multi=True,
                ),
                "networks": ResolverConfig(
                    sources=[
                        InventoryFieldSourceConfig(field="host_networks", format="csv"),
                    ],
                ),
            },
        ),
        topology=RulesConfig(
            rules=[
                TopologyRuleConfig(rule=name)
                for name in (
                    "initial_placement",
                    "hypervisor.subnet_subblocks",
                    "router.inner_placement",
                    "internet.clouds",
                    "internet.peer_links",
                    "router.outer_connectivity",
                    "localnet.placement",
                    "router.subnet_references",
                )
            ],
        ),
        topology_spec=TopologySpec(
            clients=[
                ClientSpec(
                    name="test-client",
                    cities=[
                        CitySpec(
                            location="Russia",
                            city="Moscow",
                            blocks=[
                                RouterPrimitive(peer_cities=["Frankfurt"]),
                                HypervisorClusterPrimitive(mode="large", vms_per_subnet=3),
                            ],
                        ),
                        CitySpec(
                            location="Germany",
                            city="Frankfurt",
                            blocks=[
                                RouterPrimitive(peer_cities=["Moscow"]),
                                HypervisorClusterPrimitive(mode="small", vms_per_subnet=3),
                            ],
                        ),
                    ],
                ),
            ],
        ),
        output=OutputConfig(
            per_client_maps=True,
            admin_overview=True,
            unscoped_map=False,
        ),
    )
