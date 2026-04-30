# tests/unit/config/test_schema.py
import pytest
from pydantic import ValidationError

from zabbix_automap.config.schema import AppConfig, RouterBlockConfig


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


def _custom_base(topology: object) -> dict[str, object]:
    return _base(
        {
            "generator": {
                "preset": "custom",
                "topology": topology,
            }
        }
    )


def test_custom_preset_without_topology_raises() -> None:
    with pytest.raises(ValidationError, match="topology must be non-empty"):
        AppConfig.model_validate(_custom_base(None))


def test_custom_preset_with_empty_topology_raises() -> None:
    with pytest.raises(ValidationError, match="topology must be non-empty"):
        AppConfig.model_validate(_custom_base([]))


def test_custom_preset_unknown_peer_city_raises() -> None:
    topology = [
        {
            "location": "Russia",
            "city": "SPb",
            "blocks": [{"type": "router", "peer_cities": ["Nowhere"]}],
        }
    ]
    with pytest.raises(ValidationError, match="unknown city"):
        AppConfig.model_validate(_custom_base(topology))


def test_custom_preset_peer_city_missing_router_index0_raises() -> None:
    topology = [
        {
            "location": "Russia",
            "city": "SPb",
            "blocks": [{"type": "router", "peer_cities": ["Frankfurt"]}],
        },
        {
            "location": "Germany",
            "city": "Frankfurt",
            "blocks": [{"type": "server_group", "count": 1}],  # no router index 0
        },
    ]
    with pytest.raises(ValidationError, match="no router block with index=0"):
        AppConfig.model_validate(_custom_base(topology))


def test_custom_preset_peer_city_alias_accepted() -> None:
    topology = [
        {
            "location": "Russia",
            "city": "SPb",
            "blocks": [{"type": "router", "peer_city": "Frankfurt"}],
        },
        {
            "location": "Germany",
            "city": "Frankfurt",
            "blocks": [{"type": "router"}],
        },
    ]
    cfg = AppConfig.model_validate(_custom_base(topology))
    spb = cfg.generator.topology[0]  # type: ignore[index]
    router_block = spb.blocks[0]
    assert isinstance(router_block, RouterBlockConfig)
    assert router_block.peer_cities == ["Frankfurt"]


def test_custom_preset_peer_city_and_peer_cities_raises() -> None:
    topology = [
        {
            "location": "Russia",
            "city": "SPb",
            "blocks": [
                {
                    "type": "router",
                    "peer_city": "Frankfurt",
                    "peer_cities": ["Frankfurt"],
                }
            ],
        },
        {
            "location": "Germany",
            "city": "Frankfurt",
            "blocks": [{"type": "router"}],
        },
    ]
    with pytest.raises(ValidationError):
        AppConfig.model_validate(_custom_base(topology))


def test_custom_preset_valid_topology_parses() -> None:
    topology = [
        {
            "location": "Russia",
            "city": "SPb",
            "blocks": [
                {"type": "router", "peer_cities": ["Frankfurt"]},
                {"type": "server_group", "count": 2},
                {"type": "hypervisor_cluster", "mode": "small", "vms_per_subnet": 3},
            ],
        },
        {
            "location": "Germany",
            "city": "Frankfurt",
            "blocks": [{"type": "router"}],
        },
    ]
    cfg = AppConfig.model_validate(_custom_base(topology))
    assert cfg.generator.preset == "custom"
    assert len(cfg.generator.topology) == 2  # type: ignore[arg-type]


def test_non_custom_preset_topology_field_ignored() -> None:
    cfg = AppConfig.model_validate(_base({}))
    assert cfg.generator.topology is None
