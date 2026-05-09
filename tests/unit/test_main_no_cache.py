"""Tests for the --no-cache flag on the `map` command."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from typer.testing import CliRunner

from zabbix_automap.main import app


def _write_minimal_config(tmp_path: Path) -> Path:
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "source:\n  type: zabbix\n  zabbix:\n    url: http://x\n    user: u\n    password: p\n"
        "renderer:\n  type: zabbix_sysmap\n  automap_name_prefix: x-\n"
        "  automap_description_marker: '[x]'\n"
        "topology: {rules: []}\n"
        "render_policy: {}\n"
        "output: {}\n",
        encoding="utf-8",
    )
    return cfg


def test_map_no_cache_disables_routing_cache(tmp_path: Path) -> None:
    """--no-cache → Pipeline(..., use_routing_cache=False)."""
    cfg_path = _write_minimal_config(tmp_path)
    runner = CliRunner()
    with (
        patch("zabbix_automap.main.ZabbixAPI") as zapi_cls,
        patch("zabbix_automap.main.Pipeline") as pipeline_cls,
    ):
        zapi_cls.return_value = MagicMock()
        pipeline_inst = MagicMock()
        pipeline_inst.run.return_value = MagicMock(rendered=[], errors=[])
        pipeline_cls.return_value = pipeline_inst
        result = runner.invoke(app, ["map", "--config", str(cfg_path), "--no-cache"])
    assert result.exit_code == 0, result.output
    pipeline_cls.assert_called_once()
    _, kwargs = pipeline_cls.call_args
    assert kwargs.get("use_routing_cache") is False


def test_map_default_enables_routing_cache(tmp_path: Path) -> None:
    """Without --no-cache, Pipeline gets use_routing_cache=True."""
    cfg_path = _write_minimal_config(tmp_path)
    runner = CliRunner()
    with (
        patch("zabbix_automap.main.ZabbixAPI") as zapi_cls,
        patch("zabbix_automap.main.Pipeline") as pipeline_cls,
    ):
        zapi_cls.return_value = MagicMock()
        pipeline_inst = MagicMock()
        pipeline_inst.run.return_value = MagicMock(rendered=[], errors=[])
        pipeline_cls.return_value = pipeline_inst
        result = runner.invoke(app, ["map", "--config", str(cfg_path)])
    assert result.exit_code == 0, result.output
    _, kwargs = pipeline_cls.call_args
    assert kwargs.get("use_routing_cache") is True
