# tests/unit/config/test_loader.py
import textwrap
from pathlib import Path

import pytest
import yaml

from zabbix_automap.config.loader import load_config


def test_load_valid_config(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(
        textwrap.dedent("""\
        zabbix:
          url: "http://zabbix.test"
          api_token: "abc123"
        grouping:
          strategy: inventory
          levels:
            - inventory_field: location
    """)
    )
    cfg = load_config(cfg_file)
    assert cfg.zabbix.url == "http://zabbix.test"
    assert cfg.grouping.strategy == "inventory"


def test_load_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "nonexistent.yaml")


def test_load_invalid_yaml_raises(tmp_path: Path) -> None:
    cfg_file = tmp_path / "bad.yaml"
    cfg_file.write_text("zabbix: {url: !!invalid}")
    with pytest.raises(yaml.YAMLError):
        load_config(cfg_file)
