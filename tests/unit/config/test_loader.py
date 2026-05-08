"""Tests for :func:`zabbix_automap.config.loader.load_config`."""

import textwrap
from pathlib import Path

import pytest
import yaml

from zabbix_automap.config.loader import load_config


def test_load_valid_config(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(
        textwrap.dedent("""\
        source:
          type: zabbix
          zabbix:
            url: "http://zabbix.test"
            api_token: "abc123"
        renderer:
          type: zabbix_sysmap
        topology:
          rules: []
    """)
    )
    cfg = load_config(cfg_file)
    assert cfg.source.zabbix is not None
    assert cfg.source.zabbix.url == "http://zabbix.test"
    assert cfg.source.zabbix.api_token == "abc123"


def test_load_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "nonexistent.yaml")


def test_load_invalid_yaml_raises(tmp_path: Path) -> None:
    cfg_file = tmp_path / "bad.yaml"
    cfg_file.write_text("source: {url: !!invalid}")
    with pytest.raises(yaml.YAMLError):
        load_config(cfg_file)
