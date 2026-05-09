"""F-17 — ``astar_bend_penalty`` is plumbed from search params to A*."""

from __future__ import annotations

from zabbix_automap.layout.search.staged import _LayoutParams, _make_router
from zabbix_automap.routing.astar import AStarRoutingStrategy


def test_make_router_passes_bend_penalty_to_astar() -> None:
    """Stage 2 escalation varies bend_penalty alongside cell_size_ratio so
    the search can choose a more-zigzag routing when corridor congestion
    (F-16 ``edge_overlap_px``) is the dominant cost."""
    params = _LayoutParams(
        max_columns=6,
        lane_strategy="reserved",
        astar_cell_size_ratio=8,
        astar_bend_penalty=1,
    )
    router = _make_router("astar", params=params)
    assert isinstance(router, AStarRoutingStrategy)
    assert router.bend_penalty == 1
    assert router.cell_size_ratio == 8


def test_make_router_default_bend_penalty_matches_astar_default() -> None:
    """``_LayoutParams.astar_bend_penalty`` default must equal
    ``AStarRoutingStrategy.bend_penalty`` default — otherwise pre-F-17
    candidates produced by ``_params_from_tuple`` from old serialised
    tuples would silently shift the routing behaviour."""
    params = _LayoutParams(max_columns=6, lane_strategy="reserved")
    router = _make_router("astar", params=params)
    assert isinstance(router, AStarRoutingStrategy)
    assert router.bend_penalty == AStarRoutingStrategy().bend_penalty


def test_layout_params_as_tuple_includes_bend_penalty() -> None:
    """``IterationCandidate.layout_params`` is the public history form;
    must include the bend_penalty so the smart strategy can perturb it
    and the user can read it from logs."""
    params = _LayoutParams(
        max_columns=6,
        lane_strategy="reserved",
        astar_bend_penalty=1,
    )
    keys = dict(params.as_tuple())
    assert keys["astar_bend_penalty"] == 1
