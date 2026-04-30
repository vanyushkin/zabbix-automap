# tests/unit/config/test_schema.py
import pytest
from pydantic import ValidationError

from zabbix_automap.config.schema import AppConfig


def _base(overrides: dict[str, object]) -> dict[str, object]:
    base: dict[str, object] = {
        "zabbix": {"url": "http://z", "api_token": "tok"},
        "grouping": {
            "strategy": "inventory",
            "levels": [{"inventory_field": "location"}],
        },
    }
    base.update(overrides)
    return base


def test_token_auth_accepted() -> None:
    cfg = AppConfig.model_validate(_base({}))
    assert cfg.zabbix.api_token == "tok"


def test_user_password_auth_accepted() -> None:
    cfg = AppConfig.model_validate(
        _base({"zabbix": {"url": "http://z", "user": "Admin", "password": "pass"}})
    )
    assert cfg.zabbix.user == "Admin"
    assert cfg.zabbix.api_token is None


def test_token_takes_priority_over_user_password() -> None:
    cfg = AppConfig.model_validate(
        _base({"zabbix": {"url": "http://z", "api_token": "tok", "user": "Admin", "password": "p"}})
    )
    assert cfg.zabbix.api_token == "tok"


def test_no_auth_raises() -> None:
    with pytest.raises(ValidationError, match="api_token or both user and password"):
        AppConfig.model_validate(_base({"zabbix": {"url": "http://z"}}))


def test_only_user_no_password_raises() -> None:
    with pytest.raises(ValidationError):
        AppConfig.model_validate(_base({"zabbix": {"url": "http://z", "user": "Admin"}}))


def test_defaults_applied() -> None:
    cfg = AppConfig.model_validate(_base({}))
    assert cfg.map.width == 1920
    assert cfg.layout.padding == 40
    assert cfg.connectivity.gateway_group == "Routers"
    assert cfg.dry_run is False


def test_generator_config_defaults() -> None:
    from zabbix_automap.config.schema import GeneratorConfig

    cfg = GeneratorConfig()
    assert cfg.metrics_seed is None
    assert cfg.metrics_interval == 60


def test_generator_config_metrics_seed_accepted() -> None:
    from zabbix_automap.config.schema import GeneratorConfig

    cfg = GeneratorConfig(metrics_seed=75, metrics_interval=30)
    assert cfg.metrics_seed == 75
    assert cfg.metrics_interval == 30
