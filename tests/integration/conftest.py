from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
import yaml
from zabbix_utils import ZabbixAPI

from zabbix_automap.config.app import AppConfig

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


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Filter visual parametrization to a single fixture when env var is set.

    ``scripts/test visual --fixture <name>`` exports
    ``AUTOMAP_VISUAL_FIXTURE`` so the developer inner-loop runs against one
    scale fixture only. With explicit parametrize on ``fixture_name``,
    pytest would otherwise iterate every value — drop the rest at
    collection time.
    """
    del config  # unused
    requested = os.environ.get("AUTOMAP_VISUAL_FIXTURE")
    if not requested:
        return
    kept: list[pytest.Item] = []
    for item in items:
        params = getattr(item, "callspec", None)
        param_value = getattr(params, "params", {}).get("fixture_name") if params else None
        if param_value is None or param_value == requested:
            kept.append(item)
    items[:] = kept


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


def _is_healthy(url: str, timeout_s: float = 1.0) -> bool:
    """One-shot health probe (no retries). Returns True iff Zabbix API responds."""
    payload = json.dumps({"jsonrpc": "2.0", "method": "apiinfo.version", "id": 1, "params": {}})
    data = payload.encode()
    try:
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            body: object = json.loads(resp.read())
            return isinstance(body, dict) and "result" in body
    except (OSError, json.JSONDecodeError, ValueError):
        return False


@pytest.fixture(scope="session")
def zabbix_stack() -> Generator[None, None, None]:
    """Bring up the Zabbix tests stack for the session, with cooperative reuse.

    If 8081 is already healthy at fixture entry (e.g. developer ran
    ``scripts/stack up --tests`` for fast pytest reruns), reuse it and
    leave it running at session end. Otherwise we own the lifecycle:
    bring it up, wait for ready, tear it down at session end.
    """
    health_url = f"{ZABBIX_URL}/api_jsonrpc.php"
    if _is_healthy(health_url):
        yield
        return

    subprocess.run(
        ["docker", "compose", "-p", _COMPOSE_PROJECT, "-f", _COMPOSE_FILE, "up", "-d"],
        check=True,
    )
    try:
        _wait_until_ready(health_url, _READY_TIMEOUT)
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


@pytest.fixture(scope="session", autouse=True)
def _pre_test_clean(zapi: ZabbixAPI) -> None:
    """Run shared clean_test_data once at session start.

    Ensures multi-fixture parametrized visual tests don't collide on
    shared host names (e.g. ``router-fra-00``) left over from prior
    runs. Idempotent on empty state.
    """
    from zabbix_automap.cleanup.data import clean_test_data

    clean_test_data(zapi, map_marker="[automap-managed-test]")


# Default fixture name; overridden per-test by parametrization on
# ``fixture_name`` (indirect=True) or by AUTOMAP_VISUAL_FIXTURE env var
# (set by ``scripts/test visual --fixture <name>``).
_DEFAULT_FIXTURE_NAME = "visual_topology.yaml"


@pytest.fixture(scope="session")
def fixture_name(request: pytest.FixtureRequest) -> str:
    """Return the YAML fixture filename for this test run.

    Priority:
    1. Explicit parametrization via ``@pytest.mark.parametrize(..., indirect=True)``.
    2. ``AUTOMAP_VISUAL_FIXTURE`` env var (set by ``scripts/test visual --fixture``).
    3. Default ``visual_topology.yaml`` (smoke).
    """
    param = getattr(request, "param", None)
    if isinstance(param, str):
        return param
    return os.environ.get("AUTOMAP_VISUAL_FIXTURE", _DEFAULT_FIXTURE_NAME)


@pytest.fixture(scope="session")
def app_config(fixture_name: str) -> AppConfig:
    """Load AppConfig from the chosen visual fixture and override env-specific bits.

    Reusing the developer config keeps the visual-test topology in sync with
    the demo topology — adding a city/client/primitive in one place updates
    both. Only fields that depend on the runtime stack (Zabbix URL/auth) and
    test-specific markers (map name prefix, description marker) are
    overridden; topology, enrichment, render policy, and rules ride along
    from the file.
    """
    cfg_path = Path(__file__).parent / "fixtures" / fixture_name
    data: dict[str, Any] = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))

    zbx = data.setdefault("source", {}).setdefault("zabbix", {})
    zbx["url"] = ZABBIX_URL
    if ZABBIX_TOKEN:
        zbx["api_token"] = ZABBIX_TOKEN
        zbx.pop("user", None)
        zbx.pop("password", None)
    else:
        zbx["user"] = ZABBIX_USER
        zbx["password"] = ZABBIX_PASSWORD
        zbx.pop("api_token", None)

    renderer = data.setdefault("renderer", {})
    renderer["automap_name_prefix"] = "test-automap-"
    renderer["automap_description_marker"] = "[automap-managed-test]"

    # Calibration sweeps drive run_sweep.py with --strategy {staged,smart,off};
    # the harness exports AUTOMAP_LAYOUT_STRATEGY so the visual session uses a
    # uniform search strategy across all fixtures regardless of what each YAML
    # has configured. Honoured here so a single env var trumps every fixture.
    strategy_override = os.environ.get("AUTOMAP_LAYOUT_STRATEGY")
    if strategy_override in ("staged", "smart", "off"):
        output_block = data.setdefault("output", {})
        layout_search = output_block.setdefault("layout_search", {})
        layout_search["strategy"] = strategy_override

    return AppConfig.model_validate(data)
