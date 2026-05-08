# tests/unit/test_main.py
"""Smoke tests for the CLI scaffolding (help text, missing-config errors).

Behaviour-level coverage of each command lives in :mod:`tests.unit.test_cli`.
"""

from pathlib import Path

import yaml
from typer.testing import CliRunner

from zabbix_automap.main import app

runner = CliRunner()


def _minimal_app_config_dict() -> dict[str, object]:
    return {
        "source": {"type": "zabbix", "zabbix": {"url": "http://fake/api", "api_token": "tok"}},
        "renderer": {"type": "zabbix_sysmap"},
        "topology": {"rules": []},
    }


def _write_config(tmp_path: Path) -> Path:
    cfg = tmp_path / "config.yaml"
    cfg.write_text(yaml.safe_dump(_minimal_app_config_dict()))
    return cfg


def test_map_requires_config() -> None:
    result = runner.invoke(app, ["map"])
    # should fail if config file doesn't exist, not crash with AttributeError
    assert result.exit_code != 0


def test_help_available() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "map" in result.output
    assert "generate" in result.output


def test_metrics_command_exists() -> None:
    result = runner.invoke(app, ["metrics", "--help"])
    assert result.exit_code == 0
    assert "snapshot" in result.output.lower()


def test_metrics_requires_config() -> None:
    result = runner.invoke(app, ["metrics", "--config", "nonexistent.yaml"])
    assert result.exit_code != 0


def test_metrics_requires_snapshot_or_loop(tmp_path: Path) -> None:
    cfg = _write_config(tmp_path)
    result = runner.invoke(app, ["metrics", "--config", str(cfg)])
    assert result.exit_code != 0
    assert "snapshot" in result.output.lower() or "loop" in result.output.lower()


def test_metrics_seed_out_of_range_rejected(tmp_path: Path) -> None:
    cfg = _write_config(tmp_path)
    result = runner.invoke(app, ["metrics", "--config", str(cfg), "--snapshot", "--seed", "200"])
    assert result.exit_code != 0
    assert "0" in result.output and "100" in result.output


def test_help_lists_metrics_command() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "metrics" in result.output
