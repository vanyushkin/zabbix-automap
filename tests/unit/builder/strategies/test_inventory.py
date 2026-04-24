# tests/unit/builder/strategies/test_inventory.py
from tests.conftest import make_host
from zabbix_automap.builder.strategies.inventory import InventoryStrategy
from zabbix_automap.config.schema import GroupingConfig, GroupingLevel


def _cfg(*fields: str) -> GroupingConfig:
    return GroupingConfig(
        strategy="inventory",
        levels=[GroupingLevel(inventory_field=f) for f in fields],
        fallback_label="Unknown",
    )


def test_single_level_returns_inventory_value() -> None:
    strategy = InventoryStrategy(_cfg("location"))
    host = make_host(inventory={"location": "Russia"})
    assert strategy.get_path(host) == ["Russia"]


def test_multi_level_returns_all_values() -> None:
    strategy = InventoryStrategy(_cfg("location", "site_city"))
    host = make_host(inventory={"location": "Russia", "site_city": "Moscow"})
    assert strategy.get_path(host) == ["Russia", "Moscow"]


def test_missing_field_falls_back() -> None:
    strategy = InventoryStrategy(_cfg("location", "site_city"))
    host = make_host(inventory={"location": "Russia"})
    assert strategy.get_path(host) == ["Russia", "Unknown"]


def test_empty_string_field_falls_back() -> None:
    strategy = InventoryStrategy(_cfg("location"))
    host = make_host(inventory={"location": ""})
    assert strategy.get_path(host) == ["Unknown"]


def test_no_levels_returns_empty_path() -> None:
    strategy = InventoryStrategy(GroupingConfig(strategy="inventory", levels=[]))
    host = make_host()
    assert strategy.get_path(host) == []
