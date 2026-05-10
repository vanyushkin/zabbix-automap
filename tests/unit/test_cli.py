"""CLI tests for the new Pipeline-backed entry points.

Covers the rewired ``map`` and ``generate`` commands that consume the new
:class:`~zabbix_automap.config.app.AppConfig` and dispatch to
:class:`~zabbix_automap.pipeline.Pipeline` and
:class:`~zabbix_automap.generator.orchestrator.TopologyGenerator`.

The legacy ``metrics`` command is still wired against the legacy schema
and is exercised in :mod:`tests.unit.test_main`.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import yaml
from typer.testing import CliRunner

from zabbix_automap.contracts import RenderedMap
from zabbix_automap.main import app
from zabbix_automap.pipeline import PipelineRunReport

runner = CliRunner()


# ── helpers ───────────────────────────────────────────────────────────────


def _minimal_app_config_dict() -> dict[str, object]:
    """A minimal new-schema config dict that validates as ``AppConfig``."""
    return {
        "source": {
            "type": "zabbix",
            "zabbix": {"url": "http://fake/api", "api_token": "tok"},
        },
        "renderer": {"type": "zabbix_sysmap"},
        "topology": {"rules": []},
    }


def _write_config(tmp_path: Path, data: dict[str, object]) -> Path:
    cfg = tmp_path / "test.yaml"
    cfg.write_text(yaml.safe_dump(data))
    return cfg


# ── help / arg parsing ───────────────────────────────────────────────────


def test_map_help_lists_config_option() -> None:
    result = runner.invoke(app, ["map", "--help"])
    assert result.exit_code == 0
    assert "config" in result.output.lower()


def test_map_missing_config_file_exits_nonzero() -> None:
    result = runner.invoke(app, ["map", "--config", "/no/such/file.yaml"])
    assert result.exit_code != 0


def test_generate_help_lists_cleanup_and_tag_prefix() -> None:
    result = runner.invoke(app, ["generate", "--help"])
    assert result.exit_code == 0
    out = result.output.lower()
    assert "cleanup" in out
    assert "tag-prefix" in out


# ── map command — uses new Pipeline ──────────────────────────────────────


def test_map_command_invokes_pipeline_and_logs_in(tmp_path: Path) -> None:
    cfg = _write_config(tmp_path, _minimal_app_config_dict())

    fake_zapi = MagicMock()
    fake_pipeline = MagicMock()
    fake_pipeline.run.return_value = PipelineRunReport(rendered=[], errors=[])

    with (
        patch("zabbix_automap.main.ZabbixAPI", return_value=fake_zapi) as zapi_cls,
        patch("zabbix_automap.main.Pipeline", return_value=fake_pipeline) as pipeline_cls,
    ):
        result = runner.invoke(app, ["map", "--config", str(cfg)])

    assert result.exit_code == 0, result.output
    zapi_cls.assert_called_once_with(url="http://fake/api")
    fake_zapi.login.assert_called_once_with(token="tok")
    fake_zapi.logout.assert_called_once()
    pipeline_cls.assert_called_once()
    fake_pipeline.run.assert_called_once()


def test_map_command_user_password_auth(tmp_path: Path) -> None:
    cfg_data = _minimal_app_config_dict()
    cfg_data["source"] = {
        "type": "zabbix",
        "zabbix": {
            "url": "http://fake/api",
            "user": "Admin",
            "password": "secret",
        },
    }
    cfg = _write_config(tmp_path, cfg_data)

    fake_zapi = MagicMock()
    fake_pipeline = MagicMock()
    fake_pipeline.run.return_value = PipelineRunReport(rendered=[], errors=[])

    with (
        patch("zabbix_automap.main.ZabbixAPI", return_value=fake_zapi),
        patch("zabbix_automap.main.Pipeline", return_value=fake_pipeline),
    ):
        result = runner.invoke(app, ["map", "--config", str(cfg)])

    assert result.exit_code == 0, result.output
    fake_zapi.login.assert_called_once_with(user="Admin", password="secret")


def test_map_command_missing_auth_exits_nonzero(tmp_path: Path) -> None:
    cfg_data = _minimal_app_config_dict()
    cfg_data["source"] = {
        "type": "zabbix",
        "zabbix": {"url": "http://fake/api"},
    }  # no auth
    cfg = _write_config(tmp_path, cfg_data)

    fake_zapi = MagicMock()
    with patch("zabbix_automap.main.ZabbixAPI", return_value=fake_zapi):
        result = runner.invoke(app, ["map", "--config", str(cfg)])

    assert result.exit_code != 0
    fake_zapi.login.assert_not_called()


def test_map_command_reports_rendered_maps(tmp_path: Path) -> None:
    cfg = _write_config(tmp_path, _minimal_app_config_dict())

    fake_zapi = MagicMock()
    fake_pipeline = MagicMock()
    fake_pipeline.run.return_value = PipelineRunReport(
        rendered=[
            RenderedMap(name="automap-acme", target_id="42"),
            RenderedMap(name="automap-globex", target_id="43"),
        ],
        errors=[],
    )

    with (
        patch("zabbix_automap.main.ZabbixAPI", return_value=fake_zapi),
        patch("zabbix_automap.main.Pipeline", return_value=fake_pipeline),
    ):
        result = runner.invoke(app, ["map", "--config", str(cfg)])

    assert result.exit_code == 0
    assert "2" in result.output
    assert "automap-acme" in result.output
    assert "automap-globex" in result.output


def test_map_command_reports_errors_and_exits_nonzero(tmp_path: Path) -> None:
    cfg = _write_config(tmp_path, _minimal_app_config_dict())

    fake_zapi = MagicMock()
    fake_pipeline = MagicMock()
    fake_pipeline.run.return_value = PipelineRunReport(
        rendered=[],
        errors=["client=acme: boom"],
    )

    with (
        patch("zabbix_automap.main.ZabbixAPI", return_value=fake_zapi),
        patch("zabbix_automap.main.Pipeline", return_value=fake_pipeline),
    ):
        result = runner.invoke(app, ["map", "--config", str(cfg)])

    assert result.exit_code != 0
    assert "boom" in result.output
    fake_zapi.logout.assert_called_once()


def test_map_command_dry_run_uses_capturing_renderer(tmp_path: Path) -> None:
    """--dry-run runs Pipeline with CapturingMapRenderer instead of ZabbixSysmapRenderer."""
    cfg = _write_config(tmp_path, _minimal_app_config_dict())

    fake_zapi = MagicMock()
    fake_pipeline = MagicMock()
    fake_pipeline.run.return_value = MagicMock(rendered=[], errors=[])

    with (
        patch("zabbix_automap.main.ZabbixAPI", return_value=fake_zapi),
        patch("zabbix_automap.main.Pipeline", return_value=fake_pipeline) as pipeline_cls,
        patch("zabbix_automap.main.ZabbixSysmapRenderer") as renderer_cls,
    ):
        result = runner.invoke(app, ["map", "--config", str(cfg), "--dry-run"])

    assert result.exit_code == 0, result.output
    # Pipeline IS called in dry-run mode (with CapturingMapRenderer)
    pipeline_cls.assert_called_once()
    fake_pipeline.run.assert_called_once()
    # ZabbixSysmapRenderer must NOT be called — that's the whole point
    renderer_cls.assert_not_called()
    fake_zapi.logout.assert_called_once()


# ── generate command — uses new TopologyGenerator ────────────────────────


def test_generate_without_topology_spec_exits_nonzero(tmp_path: Path) -> None:
    cfg = _write_config(tmp_path, _minimal_app_config_dict())

    fake_zapi = MagicMock()
    with patch("zabbix_automap.main.ZabbixAPI", return_value=fake_zapi):
        result = runner.invoke(app, ["generate", "--config", str(cfg)])

    assert result.exit_code != 0
    assert "topology_spec" in result.output


def test_generate_invokes_topology_generator(tmp_path: Path) -> None:
    cfg_data = _minimal_app_config_dict()
    cfg_data["topology_spec"] = {"clients": [], "shared": []}
    cfg = _write_config(tmp_path, cfg_data)

    fake_zapi = MagicMock()
    fake_generator = MagicMock()
    fake_generator.generate.return_value = []

    with (
        patch("zabbix_automap.main.ZabbixAPI", return_value=fake_zapi),
        patch("zabbix_automap.main.TopologyGenerator", return_value=fake_generator) as gen_cls,
        patch("zabbix_automap.main.ZabbixHostWriter") as writer_cls,
    ):
        result = runner.invoke(app, ["generate", "--config", str(cfg)])

    assert result.exit_code == 0, result.output
    writer_cls.assert_called_once_with(zapi=fake_zapi)
    gen_cls.assert_called_once()
    fake_generator.generate.assert_called_once()
    fake_zapi.logout.assert_called_once()


def test_generate_cleanup_requires_yes_flag(tmp_path: Path) -> None:
    cfg = _write_config(tmp_path, _minimal_app_config_dict())

    fake_zapi = MagicMock()
    with (
        patch("zabbix_automap.main.ZabbixAPI", return_value=fake_zapi),
        patch("zabbix_automap.main.run_cleanup") as cleanup_fn,
    ):
        result = runner.invoke(app, ["generate", "--config", str(cfg), "--cleanup"])

    assert result.exit_code != 0
    cleanup_fn.assert_not_called()


def test_generate_cleanup_with_yes_invokes_run_cleanup(tmp_path: Path) -> None:
    cfg = _write_config(tmp_path, _minimal_app_config_dict())

    fake_zapi = MagicMock()
    fake_report = MagicMock()
    fake_report.map_report.removed_maps = []
    fake_report.hosts_removed = 0
    fake_report.errors = []

    with (
        patch("zabbix_automap.main.ZabbixAPI", return_value=fake_zapi),
        patch("zabbix_automap.main.ZabbixSysmapRenderer") as renderer_cls,
        patch("zabbix_automap.main.run_cleanup", return_value=fake_report) as cleanup_fn,
    ):
        result = runner.invoke(app, ["generate", "--config", str(cfg), "--cleanup", "--yes"])

    assert result.exit_code == 0, result.output
    renderer_cls.assert_called_once()
    cleanup_fn.assert_called_once()
    fake_zapi.logout.assert_called_once()
