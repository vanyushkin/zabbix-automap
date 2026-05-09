"""Deterministic IP allocators used by generator factories.

``public_ip`` carves the RFC 6598 carrier-grade-NAT range
(``100.64.0.0/10``) into per-group ``/24`` slots so generator runs with
many ``addressing=public`` server groups never collide and never emit
invalid IPv4 octets. RFC 6598 reserves 100.64.0.0/10 as
"shared address space" for service-provider NAT — semantically a clean
fit for synthetic-but-public addressing in test data.

Layout: ``100.{64 + group_index // 256}.{group_index % 256}.{host_index + 1}``
giving up to 16,384 groups × 254 hosts/group (~4M usable addresses)
before the second octet would leave the /10. ``private_ip`` keeps the
legacy ``10.99.99.x`` layout for ``addressing="private"`` rack
scenarios.

The previous layout (``203.0.113.{group_index * 16 + host_index + 1}``,
TEST-NET-3 / RFC 5737) only had 254 usable addresses and silently
overflowed past 16 groups. See iterative-layout-findings.md F-9.
"""

from __future__ import annotations

_CGN_FIRST_OCTET = 100
_CGN_SECOND_BASE = 64
_CGN_GROUPS_PER_SECOND_OCTET = 256
_HOST_OCTET_MAX = 254


def public_ip(group_index: int, host_index: int) -> str:
    """Return a deterministic CGN-pool IP for the (group, host) pair.

    Layout: ``100.{64 + group_index // 256}.{group_index % 256}.{host_index + 1}``.
    The first 64 groups (``group_index`` 0-63) all live in
    ``100.64.<gi>.0/24``; groups 64-255 spill into ``100.64.<gi>.0/24``
    via the third octet, and beyond that the second octet advances.

    Raises ``ValueError`` when ``host_index`` would push the fourth
    octet past 254 — at that point the caller should switch to
    ``addressing="private"`` or split the group.
    """
    if host_index < 0 or host_index >= _HOST_OCTET_MAX:
        raise ValueError(
            f"public_ip exhausted host index {host_index} in group {group_index}; "
            "switch addressing='private' for groups requiring >254 hosts."
        )
    if group_index < 0:
        raise ValueError(f"public_ip requires non-negative group_index, got {group_index}")
    second = _CGN_SECOND_BASE + group_index // _CGN_GROUPS_PER_SECOND_OCTET
    third = group_index % _CGN_GROUPS_PER_SECOND_OCTET
    fourth = host_index + 1
    return f"{_CGN_FIRST_OCTET}.{second}.{third}.{fourth}"


def private_ip(host_index: int) -> str:
    """Return the legacy 10.99.99.{i+1} address for the rack scenario."""
    return f"10.99.99.{host_index + 1}"
