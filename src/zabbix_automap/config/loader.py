from pathlib import Path

import yaml

from zabbix_automap.config.schema import AppConfig


def load_config(path: str | Path) -> AppConfig:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return AppConfig.model_validate(data)
