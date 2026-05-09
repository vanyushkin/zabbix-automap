"""Deterministic IP allocator: TEST-NET-3 for public, RFC 1918 for private."""

from __future__ import annotations

import ipaddress

import pytest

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


# --- F-9 reproducer ---------------------------------------------------------
#
# `public_ip` used to return ``203.0.113.{group_index * 16 + host_index + 1}``
# and would silently produce invalid octets (>254) past 16 groups. Three new
# fixtures (visual_topology_iterative/_ultrawide/_multivariant) each have
# multiple ``server_group`` blocks with ``addressing: public``; their cumulative
# group_index exceeds 16 within a single pytest session, breaking host creation
# at the Zabbix API. The reproducer locks the contract: every (gi, hi) pair
# inside sane bounds must yield a valid IPv4 address.


def test_public_ip_handles_large_group_index() -> None:
    """group_index=20, host_index=0 used to produce 203.0.113.321 (invalid).

    public_ip MUST always produce a valid IPv4 address regardless of
    (group_index, host_index) within sane bounds (< 64 groups, < 254 hosts/group).
    """
    for gi in range(0, 64):
        for hi in range(0, 254):
            ip = public_ip(group_index=gi, host_index=hi)
            # ipaddress.IPv4Address raises if any octet > 255
            ipaddress.IPv4Address(ip)


def test_public_ip_addresses_are_unique() -> None:
    """Within sane bounds, distinct (gi, hi) pairs must produce distinct IPs."""
    seen: set[str] = set()
    for gi in range(0, 64):
        for hi in range(0, 254):
            ip = public_ip(group_index=gi, host_index=hi)
            assert ip not in seen, f"duplicate IP {ip} from ({gi}, {hi})"
            seen.add(ip)


def test_public_ip_raises_when_host_index_exhausts_octet() -> None:
    """When host_index would push the fourth octet past 254, fail loudly."""
    with pytest.raises(ValueError, match="exhausted"):
        public_ip(group_index=0, host_index=254)
