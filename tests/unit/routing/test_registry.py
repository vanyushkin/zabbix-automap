from __future__ import annotations

import pytest

from zabbix_automap.routing import ROUTERS, EdgeRouter


def test_routers_registry_contains_all_strategies() -> None:
    assert set(ROUTERS.keys()) == {"lane_track", "gap_fill", "astar", "hybrid"}


def test_routers_registry_values_are_edgerouter_instances() -> None:
    for name, cls in ROUTERS.items():
        assert isinstance(cls(), EdgeRouter), f"{name} is not an EdgeRouter"


def test_unknown_strategy_lookup_raises_keyerror() -> None:
    with pytest.raises(KeyError):
        _ = ROUTERS["does_not_exist"]
