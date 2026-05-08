"""Deterministic VPN-IP allocator for ServerGroupFactory.

Mirrors :mod:`_ip_alloc` but for the optional ``vpn_localnet`` segment a
server group declares. Allocates from offset 50 onwards inside the segment
to avoid colliding with router-allocated low addresses (10.0.0.1, .2, ...)
and gateway/DHCP usage.
"""

from __future__ import annotations

import ipaddress

_VPN_HOST_OFFSET = 50


def vpn_ip(segment: str, host_index: int) -> str:
    """Return a deterministic IP inside ``segment`` for the given host index.

    Raises :class:`ValueError` when the resulting offset would exceed the
    network's address space — caller should choose a wider segment.
    """
    network = ipaddress.ip_network(segment)
    offset = _VPN_HOST_OFFSET + host_index
    if offset >= network.num_addresses - 1:  # -1 reserves the broadcast
        raise ValueError(
            f"vpn_ip overflow: segment {segment} only has {network.num_addresses} "
            f"addresses; offset {offset} exceeds the usable range."
        )
    addr = network.network_address + offset
    return str(addr)
