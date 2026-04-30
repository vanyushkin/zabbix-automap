# tests/unit/test_main.py
from pathlib import Path

from typer.testing import CliRunner

from zabbix_automap.main import app

runner = CliRunner()


def test_map_requires_config() -> None:
    result = runner.invoke(app, ["map"])
    # should fail if config file doesn't exist, not crash with AttributeError
    assert result.exit_code != 0


def test_generate_cleanup_requires_yes_flag(tmp_path: Path) -> None:
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "zabbix:\n  url: http://z\n  api_token: tok\n"
        "grouping:\n  strategy: inventory\n  levels: []\n"
    )
    result = runner.invoke(app, ["generate", "--config", str(cfg), "--cleanup"])
    assert result.exit_code != 0
    assert "--yes" in result.output or "confirm" in result.output.lower()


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
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "zabbix:\n  url: http://z\n  api_token: tok\n"
        "grouping:\n  strategy: inventory\n  levels: []\n"
    )
    result = runner.invoke(app, ["metrics", "--config", str(cfg)])
    assert result.exit_code != 0
    assert "snapshot" in result.output.lower() or "loop" in result.output.lower()


def test_metrics_seed_out_of_range_rejected(tmp_path: Path) -> None:
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "zabbix:\n  url: http://z\n  api_token: tok\n"
        "grouping:\n  strategy: inventory\n  levels: []\n"
    )
    result = runner.invoke(app, ["metrics", "--config", str(cfg), "--snapshot", "--seed", "200"])
    assert result.exit_code != 0
    assert "0" in result.output and "100" in result.output


def test_help_lists_metrics_command() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "metrics" in result.output
