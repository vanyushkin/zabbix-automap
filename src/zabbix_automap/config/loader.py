"""Helper for loading and validating an :class:`AppConfig` from a YAML file."""

from __future__ import annotations

from pathlib import Path

import yaml

from zabbix_automap.config.app import AppConfig


def load_config(path: str | Path) -> AppConfig:
    """Read ``path`` as YAML and validate it against :class:`AppConfig`."""
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return AppConfig.model_validate(data)
