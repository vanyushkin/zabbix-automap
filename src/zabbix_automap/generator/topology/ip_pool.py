from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field

_PUBLIC_NETWORKS = [
    ipaddress.IPv4Network("203.0.113.0/24"),
    ipaddress.IPv4Network("198.51.100.0/24"),
    ipaddress.IPv4Network("192.0.2.0/24"),
]

# Truly globally-routable ranges (is_private=False in all Python versions)
_ROUTABLE_NETWORKS = [
    ipaddress.IPv4Network("4.0.0.0/8"),
    ipaddress.IPv4Network("8.8.0.0/24"),
    ipaddress.IPv4Network("1.1.0.0/24"),
]


@dataclass
class IpPool:
    seed: int  # stored for consumers (e.g. HypervisorCluster) to derive per-city RNG
    _public_offsets: list[int] = field(
        default_factory=lambda: [1] * len(_PUBLIC_NETWORKS), init=False, repr=False
    )
    _public_rr: int = field(default=0, init=False, repr=False)
    _routable_offsets: list[int] = field(
        default_factory=lambda: [1] * len(_ROUTABLE_NETWORKS), init=False, repr=False
    )
    _routable_rr: int = field(default=0, init=False, repr=False)
    _subnet_counter: int = field(default=0, init=False, repr=False)
    _subnet_host_offsets: dict[str, int] = field(
        default_factory=dict, init=False, repr=False
    )

    def next_public_ip(self) -> str:
        net_idx = self._public_rr % len(_PUBLIC_NETWORKS)
        ip = str(_PUBLIC_NETWORKS[net_idx].network_address + self._public_offsets[net_idx])
        self._public_offsets[net_idx] += 1
        self._public_rr += 1
        return ip

    def next_routable_ip(self) -> str:
        """Return a truly globally-routable IP (is_private=False across all Python versions)."""
        net_idx = self._routable_rr % len(_ROUTABLE_NETWORKS)
        ip = str(_ROUTABLE_NETWORKS[net_idx].network_address + self._routable_offsets[net_idx])
        self._routable_offsets[net_idx] += 1
        self._routable_rr += 1
        return ip

    def next_private_subnet(self) -> str:
        loc_idx = self._subnet_counter // 256
        cls_idx = self._subnet_counter % 256
        subnet = f"10.{loc_idx}.{cls_idx}.0/24"
        self._subnet_host_offsets[subnet] = 2  # .1 reserved for gateway
        self._subnet_counter += 1
        return subnet

    def next_private_ip(self, subnet: str) -> str:
        offset = self._subnet_host_offsets[subnet]
        net = ipaddress.IPv4Network(subnet)
        ip = str(net.network_address + offset)
        self._subnet_host_offsets[subnet] += 1
        return ip
