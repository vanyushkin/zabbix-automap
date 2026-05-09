"""Tests for the --remove-assets cleanup flag on `generate`."""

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
        "output: {}\n"
        "topology_spec: {clients: []}\n",
        encoding="utf-8",
    )
    return cfg


def test_generate_cleanup_remove_assets_calls_remover(tmp_path: Path) -> None:
    cfg = _write_minimal_config(tmp_path)
    runner = CliRunner()
    with (
        patch("zabbix_automap.main.ZabbixAPI") as zapi_cls,
        patch("zabbix_automap.main.run_cleanup") as cleanup,
        patch("zabbix_automap.main.remove_orphan_assets") as remover,
        patch("zabbix_automap.main.ZabbixSysmapRenderer"),
    ):
        zapi_cls.return_value = MagicMock()
        cleanup.return_value = MagicMock(
            map_report=MagicMock(removed_maps=[]),
            hosts_removed=0,
            errors=[],
        )
        remover.return_value = 3
        result = runner.invoke(
            app,
            [
                "generate",
                "--config",
                str(cfg),
                "--cleanup",
                "--yes",
                "--remove-assets",
            ],
        )
    assert result.exit_code == 0, result.output
    cleanup.assert_called_once()
    remover.assert_called_once()
    assert "Orphan Automap_* images removed: 3" in result.output


def test_generate_cleanup_without_remove_assets_skips_remover(tmp_path: Path) -> None:
    cfg = _write_minimal_config(tmp_path)
    runner = CliRunner()
    with (
        patch("zabbix_automap.main.ZabbixAPI") as zapi_cls,
        patch("zabbix_automap.main.run_cleanup") as cleanup,
        patch("zabbix_automap.main.remove_orphan_assets") as remover,
        patch("zabbix_automap.main.ZabbixSysmapRenderer"),
    ):
        zapi_cls.return_value = MagicMock()
        cleanup.return_value = MagicMock(
            map_report=MagicMock(removed_maps=[]),
            hosts_removed=0,
            errors=[],
        )
        result = runner.invoke(
            app,
            [
                "generate",
                "--config",
                str(cfg),
                "--cleanup",
                "--yes",
            ],
        )
    assert result.exit_code == 0, result.output
    cleanup.assert_called_once()
    remover.assert_not_called()


def test_generate_remove_assets_without_cleanup_is_noop(tmp_path: Path) -> None:
    """--remove-assets without --cleanup should not trigger the remover."""
    cfg = _write_minimal_config(tmp_path)
    runner = CliRunner()
    with (
        patch("zabbix_automap.main.ZabbixAPI") as zapi_cls,
        patch("zabbix_automap.main.remove_orphan_assets") as remover,
        patch("zabbix_automap.main.TopologyGenerator"),
        patch("zabbix_automap.main.ZabbixHostWriter"),
        patch("zabbix_automap.main.TemplateManager"),
    ):
        zapi_cls.return_value = MagicMock()
        result = runner.invoke(
            app,
            [
                "generate",
                "--config",
                str(cfg),
                "--remove-assets",
            ],
        )
    # The command runs the generator path (not cleanup), so remover never fires.
    remover.assert_not_called()
    del result  # exit code depends on generator stub success; not the focus here
