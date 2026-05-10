"""Contract tests for the routing layer base module."""

from __future__ import annotations

from zabbix_automap.routing.base import EdgeRouter, RoutingPreconditionError


def test_routing_precondition_error_is_runtime_error() -> None:
    assert issubclass(RoutingPreconditionError, RuntimeError)


def test_routing_precondition_error_carries_message() -> None:
    err = RoutingPreconditionError("LaneTrack requires lane_grid")
    assert "LaneTrack requires lane_grid" in str(err)


def test_edge_router_protocol_still_runtime_checkable() -> None:
    class _DummyRouter:
        name = "dummy"

        def route(self, layout):  # type: ignore[no-untyped-def]
            """Stub for Protocol parity."""
            return layout

        def route_subset(self, layout, links):  # type: ignore[no-untyped-def]
            """Stub for Protocol parity."""
            del links
            return layout

    assert isinstance(_DummyRouter(), EdgeRouter)
