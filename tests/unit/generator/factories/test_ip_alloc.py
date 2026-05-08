"""Deterministic IP allocator: TEST-NET-3 for public, RFC 1918 for private."""

from __future__ import annotations

from zabbix_automap.generator.factories._ip_alloc import (
    private_ip,
    public_ip,
)


def test_public_ip_in_test_net_3() -> None:
    ip = public_ip(group_index=0, host_index=0)
    assert ip.startswith("203.0.113.")


def test_public_ip_deterministic_per_group_and_host() -> None:
    a = public_ip(group_index=2, host_index=3)
    b = public_ip(group_index=2, host_index=3)
    assert a == b


def test_public_ip_unique_within_one_group_run() -> None:
    seen = {public_ip(group_index=1, host_index=i) for i in range(8)}
    assert len(seen) == 8


def test_public_ip_groups_do_not_collide_within_first_16() -> None:
    g0 = {public_ip(group_index=0, host_index=i) for i in range(16)}
    g1 = {public_ip(group_index=1, host_index=i) for i in range(16)}
    assert g0.isdisjoint(g1)


def test_private_ip_is_legacy_layout() -> None:
    assert private_ip(host_index=0) == "10.99.99.1"
    assert private_ip(host_index=4) == "10.99.99.5"
