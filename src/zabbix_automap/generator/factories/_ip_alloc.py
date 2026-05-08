"""Deterministic IP allocators used by generator factories.

``public_ip`` carves the documentation TEST-NET-3 range (203.0.113.0/24,
RFC 5737) into 16-host slots so the first 16 ``server_group`` blocks per
run can each get a non-overlapping /28-style prefix. ``private_ip`` keeps
the legacy 10.99.99.x layout for ``addressing="private"`` rack scenarios.
"""

from __future__ import annotations

_TEST_NET_3_PREFIX = "203.0.113."
_TEST_NET_3_SLOT_SIZE = 16


def public_ip(group_index: int, host_index: int) -> str:
    """Return a deterministic TEST-NET-3 IP for the (group, host) pair.

    Layout: ``203.0.113.{group_index * 16 + host_index + 1}``. Up to 16
    groups (indices 0-15) of 16 hosts each share the /24 cleanly. Larger
    counts are mathematically still unique within a run but begin to
    overlap once ``group_index * 16 + host_index + 1`` exceeds 254.
    Callers requiring more space should switch addressing="private".
    """
    octet = group_index * _TEST_NET_3_SLOT_SIZE + host_index + 1
    return f"{_TEST_NET_3_PREFIX}{octet}"


def private_ip(host_index: int) -> str:
    """Return the legacy 10.99.99.{i+1} address for the rack scenario."""
    return f"10.99.99.{host_index + 1}"
