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
    assert cfg.topology == []


def test_generator_config_metrics_seed_accepted() -> None:
    from zabbix_automap.config.schema import GeneratorConfig

    cfg = GeneratorConfig(metrics_seed=75, metrics_interval=30)
    assert cfg.metrics_seed == 75
    assert cfg.metrics_interval == 30


def _with_topology(topology: object) -> dict[str, object]:
    return _base({"generator": {"topology": topology}})


def test_topology_unknown_peer_city_raises() -> None:
    topology = [
        {
            "location": "Russia",
            "city": "SPb",
            "blocks": [{"type": "router", "peer_cities": ["Nowhere"]}],
        }
    ]
    with pytest.raises(ValidationError, match="unknown city"):
        AppConfig.model_validate(_with_topology(topology))


def test_topology_peer_city_missing_router_index0_raises() -> None:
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
        AppConfig.model_validate(_with_topology(topology))


def test_topology_peer_city_alias_accepted() -> None:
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
    cfg = AppConfig.model_validate(_with_topology(topology))
    spb = cfg.generator.topology[0]
    router_block = spb.blocks[0]
    assert isinstance(router_block, RouterBlockConfig)
    assert router_block.peer_cities == ["Frankfurt"]


def test_topology_peer_city_and_peer_cities_raises() -> None:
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
        AppConfig.model_validate(_with_topology(topology))


def test_topology_valid_parses() -> None:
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
    cfg = AppConfig.model_validate(_with_topology(topology))
    assert len(cfg.generator.topology) == 2


def test_empty_topology_is_valid_at_parse_time() -> None:
    cfg = AppConfig.model_validate(_base({}))
    assert cfg.generator.topology == []


def test_router_os_type_defaults_to_linux() -> None:
    block = RouterBlockConfig()
    assert block.os_type == "linux"


def test_router_os_type_snmp_accepted() -> None:
    block = RouterBlockConfig(os_type="snmp")
    assert block.os_type == "snmp"


def test_router_os_type_invalid_raises() -> None:
    with pytest.raises(ValidationError):
        RouterBlockConfig(os_type="windows")  # type: ignore[arg-type]


def test_map_auto_size_defaults_false() -> None:
    cfg = AppConfig.model_validate(_base({}))
    assert cfg.map.auto_size is False


def test_map_auto_size_true_accepted() -> None:
    cfg = AppConfig.model_validate(_base({"map": {"auto_size": True}}))
    assert cfg.map.auto_size is True


def test_map_width_zero_raises() -> None:
    with pytest.raises(ValidationError):
        AppConfig.model_validate(_base({"map": {"width": 0, "height": 1080}}))


def test_map_height_negative_raises() -> None:
    with pytest.raises(ValidationError):
        AppConfig.model_validate(_base({"map": {"width": 1920, "height": -1}}))


def test_layout_max_columns_zero_raises() -> None:
    with pytest.raises(ValidationError):
        AppConfig.model_validate(_base({"layout": {"max_columns": 0}}))


def test_layout_host_size_zero_raises() -> None:
    with pytest.raises(ValidationError):
        AppConfig.model_validate(_base({"layout": {"host_size": 0}}))


def test_layout_padding_zero_accepted() -> None:
    cfg = AppConfig.model_validate(_base({"layout": {"padding": 0}}))
    assert cfg.layout.padding == 0
