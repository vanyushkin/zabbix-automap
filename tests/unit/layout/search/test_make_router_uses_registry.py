"""_make_router dispatches via routing.ROUTERS — new param-free routers need no staged.py edits."""

from __future__ import annotations

import pytest

from zabbix_automap.layout.search.staged import _LayoutParams, _make_router
from zabbix_automap.routing import ROUTERS
from zabbix_automap.routing.base import EdgeRouter


def _baseline_params() -> _LayoutParams:
    return _LayoutParams(max_columns=4, lane_strategy="reserved")


def test_make_router_handles_every_registered_strategy() -> None:
    params = _baseline_params()
    for name in ROUTERS:
        router = _make_router(name, params=params, use_cache=False)
        assert isinstance(router, EdgeRouter), f"{name} did not produce an EdgeRouter"


def test_make_router_rejects_unknown_strategy() -> None:
    with pytest.raises(ValueError, match="unknown routing strategy"):
        _make_router("not_a_real_router", params=_baseline_params(), use_cache=False)
