"""Smoke tests for the `zabbix-automap generate` CLI command.

End-to-end coverage with `ZabbixAPI`, `ZabbixHostWriter`, and `TemplateManager`
mocked at the boundary, so:

* the topology_spec roundtrip from YAML → ``TopologyGenerator`` actually runs;
* primitive validators (subnet bounds, peer-city existence) are exercised through
  the same code path users hit in production;
* exit codes / stderr messages are pinned.

Closes the M1 audit gap "no CLI integration test for `generate`" in the PR #3
hardening pass.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from zabbix_automap.main import app

runner = CliRunner()


def _write_config(
    tmp_path: Path,
    *,
    topology_spec: str | None,
) -> Path:
    """Compose a minimal but valid AppConfig YAML.

    ``topology_spec`` is interpolated as a YAML fragment; pass ``None`` to
    omit the section entirely (exercises the "no spec configured" error
    branch).
    """
    body = (
        "source:\n  type: zabbix\n  zabbix:\n    url: http://x\n    api_token: tok\n"
        "renderer:\n  type: zabbix_sysmap\n  automap_name_prefix: x-\n"
        "  automap_description_marker: '[x]'\n"
        "topology: {rules: []}\n"
        "render_policy: {}\n"
        "output:\n  unscoped_map: true\n  admin_overview: false\n"
        "  per_client_maps: false\n"
    )
    if topology_spec is not None:
        body += topology_spec
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(body, encoding="utf-8")
    return cfg_path


@contextmanager
def _patched_zabbix_clients() -> Iterator[dict[str, MagicMock]]:
    """Patch every external boundary `generate` touches: API, writer, templates.

    Yields a mapping ``{"zapi", "writer", "tpl"}`` of mock classes so each test
    can configure ``return_value`` / ``side_effect`` per scenario without
    rebuilding the patch set.
    """
    with ExitStack() as stack:
        targets = {
            "zapi": stack.enter_context(patch("zabbix_automap.main.ZabbixAPI")),
            "writer": stack.enter_context(patch("zabbix_automap.main.ZabbixHostWriter")),
            "tpl": stack.enter_context(patch("zabbix_automap.main.TemplateManager")),
        }
        yield targets


def test_generate_help_lists_command() -> None:
    result = runner.invoke(app, ["generate", "--help"])
    assert result.exit_code == 0
    assert "topology_spec" in result.output


def test_generate_with_minimal_spec_creates_hosts(tmp_path: Path) -> None:
    """Happy-path: a one-router/one-server city produces 2 hosts via
    ``ZabbixHostWriter`` and the CLI prints the count."""
    spec = (
        "topology_spec:\n"
        "  shared:\n"
        "    - location: Russia\n"
        "      city: Moscow\n"
        "      blocks:\n"
        "        - {type: router, index: 0}\n"
        "        - {type: server_group, count: 1, role: app}\n"
    )
    cfg_path = _write_config(tmp_path, topology_spec=spec)

    with _patched_zabbix_clients() as mocks:
        mocks["zapi"].return_value = MagicMock()
        writer_inst = MagicMock()
        writer_inst.ensure_group.return_value = "10"
        writer_inst.create_host.side_effect = [str(i) for i in range(1, 100)]
        mocks["writer"].return_value = writer_inst
        mocks["tpl"].return_value = MagicMock(
            ensure_templates=MagicMock(return_value={"linux": "20001"})
        )

        result = runner.invoke(app, ["generate", "--config", str(cfg_path)])

    assert result.exit_code == 0, result.output
    assert "Created 2 hosts" in result.output
    # Each primitive went through writer.create_host once for its sole host.
    assert writer_inst.create_host.call_count == 2


def test_generate_without_topology_spec_errors(tmp_path: Path) -> None:
    """``generate`` requires a topology_spec block; clear error + non-zero
    exit when missing."""
    cfg_path = _write_config(tmp_path, topology_spec=None)

    with _patched_zabbix_clients() as mocks:
        mocks["zapi"].return_value = MagicMock()
        result = runner.invoke(app, ["generate", "--config", str(cfg_path)])

    assert result.exit_code != 0
    assert "topology_spec" in result.output


def test_generate_logs_out_zapi_on_success(tmp_path: Path) -> None:
    spec = (
        "topology_spec:\n"
        "  shared:\n"
        "    - location: L\n"
        "      city: C\n"
        "      blocks:\n"
        "        - {type: router, index: 0}\n"
    )
    cfg_path = _write_config(tmp_path, topology_spec=spec)

    with _patched_zabbix_clients() as mocks:
        zapi_inst = MagicMock()
        mocks["zapi"].return_value = zapi_inst
        mocks["writer"].return_value = MagicMock(
            ensure_group=MagicMock(return_value="g"),
            create_host=MagicMock(return_value="h"),
        )
        mocks["tpl"].return_value = MagicMock(ensure_templates=MagicMock(return_value={}))

        result = runner.invoke(app, ["generate", "--config", str(cfg_path)])

    assert result.exit_code == 0, result.output
    zapi_inst.logout.assert_called_once()


@pytest.mark.parametrize(
    ("bad_spec", "expected_match"),
    [
        # subnet_count out of range — caught by HypervisorClusterPrimitive.Field(le=256)
        (
            "topology_spec:\n"
            "  shared:\n"
            "    - location: L\n"
            "      city: C\n"
            "      blocks:\n"
            "        - {type: hypervisor_cluster, subnet_count: 1000}\n",
            "subnet_count",
        ),
        # peer city missing index-0 router — caught by TopologySpec.model_validator
        (
            "topology_spec:\n"
            "  shared:\n"
            "    - location: L\n"
            "      city: C\n"
            "      blocks:\n"
            "        - {type: router, index: 0, peer_cities: [Nowhere]}\n",
            "peer city",
        ),
    ],
    ids=["subnet_count-overflow", "missing-peer-router"],
)
def test_generate_rejects_invalid_topology_spec(
    tmp_path: Path, bad_spec: str, expected_match: str
) -> None:
    """Pydantic validators must reject bad specs at config-load time, before
    any Zabbix API call. Asserts both that the error is loud and that the
    blast radius is contained (no writer instantiated)."""
    cfg_path = _write_config(tmp_path, topology_spec=bad_spec)

    with _patched_zabbix_clients() as mocks:
        mocks["zapi"].return_value = MagicMock()
        result = runner.invoke(app, ["generate", "--config", str(cfg_path)])

    assert result.exit_code != 0
    haystack = (result.output + (result.stderr or "")).lower()
    assert expected_match.lower() in haystack, result.output
    mocks["writer"].assert_not_called()
