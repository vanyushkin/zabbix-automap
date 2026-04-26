# tests/unit/generator/test_ip_pool.py
from __future__ import annotations

import ipaddress

import pytest

from zabbix_automap.generator.topology.ip_pool import IpPool


def test_public_ips_are_rfc5737() -> None:
    pool = IpPool(seed=0)
    ip = pool.next_public_ip()
    addr = ipaddress.IPv4Address(ip)
    rfc = [
        ipaddress.IPv4Network("203.0.113.0/24"),
        ipaddress.IPv4Network("198.51.100.0/24"),
        ipaddress.IPv4Network("192.0.2.0/24"),
    ]
    assert any(addr in net for net in rfc)


def test_public_ips_no_duplicates_within_run() -> None:
    pool = IpPool(seed=0)
    ips = [pool.next_public_ip() for _ in range(30)]
    assert len(ips) == len(set(ips))


def test_private_subnet_format() -> None:
    pool = IpPool(seed=0)
    subnet = pool.next_private_subnet()
    net = ipaddress.IPv4Network(subnet)
    assert net.prefixlen == 24
    assert str(net.network_address).startswith("10.")


def test_private_subnets_no_duplicates() -> None:
    pool = IpPool(seed=0)
    subnets = [pool.next_private_subnet() for _ in range(20)]
    assert len(subnets) == len(set(subnets))


def test_private_ip_within_subnet() -> None:
    pool = IpPool(seed=0)
    subnet = pool.next_private_subnet()
    ip = pool.next_private_ip(subnet)
    net = ipaddress.IPv4Network(subnet)
    assert ipaddress.IPv4Address(ip) in net


def test_private_ip_starts_at_dot_two() -> None:
    pool = IpPool(seed=0)
    subnet = pool.next_private_subnet()
    ip = pool.next_private_ip(subnet)
    assert ip.endswith(".2"), f"Expected first host at .2, got {ip}"


def test_private_ips_sequential_no_duplicates() -> None:
    pool = IpPool(seed=0)
    subnet = pool.next_private_subnet()
    ips = [pool.next_private_ip(subnet) for _ in range(10)]
    assert len(ips) == len(set(ips))


def test_deterministic_with_same_seed() -> None:
    pool1 = IpPool(seed=42)
    pool2 = IpPool(seed=42)
    for _ in range(5):
        assert pool1.next_public_ip() == pool2.next_public_ip()
        s1 = pool1.next_private_subnet()
        s2 = pool2.next_private_subnet()
        assert s1 == s2
        assert pool1.next_private_ip(s1) == pool2.next_private_ip(s2)
