"""Tests for the clean-test-state CLI command."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from typer.testing import CliRunner

from zabbix_automap.main import app


def test_clean_test_state_invokes_cleaner(tmp_path: Path) -> None:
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
    runner = CliRunner()
    with (
        patch("zabbix_automap.main.ZabbixAPI") as zapi_cls,
        patch("zabbix_automap.main.clean_test_data") as cleaner,
    ):
        zapi_cls.return_value = MagicMock()
        cleaner.return_value = MagicMock(
            hosts_removed=0, hosts_skipped=0, maps_removed=0, images_removed=0, errors=[]
        )
        result = runner.invoke(app, ["clean-test-state", "--config", str(cfg)])
    assert result.exit_code == 0, result.output
    cleaner.assert_called_once()


def test_clean_test_state_exits_nonzero_on_errors(tmp_path: Path) -> None:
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
    runner = CliRunner()
    with (
        patch("zabbix_automap.main.ZabbixAPI") as zapi_cls,
        patch("zabbix_automap.main.clean_test_data") as cleaner,
    ):
        zapi_cls.return_value = MagicMock()
        cleaner.return_value = MagicMock(
            hosts_removed=0,
            hosts_skipped=1,
            maps_removed=0,
            images_removed=0,
            errors=["host.delete failed: boom"],
        )
        result = runner.invoke(app, ["clean-test-state", "--config", str(cfg)])
    assert result.exit_code != 0
