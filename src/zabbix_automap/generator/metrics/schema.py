"""Constants describing per-OS partitions, interfaces, services, and metric value ranges."""

from __future__ import annotations

from typing import Literal

OsType = Literal["linux", "windows", "snmp"]

# Partitions per OS; affected_index wraps into this list
PARTITIONS: dict[str, list[str]] = {
    "linux": ["/", "/var", "/home", "/data"],
    "windows": ["C:", "D:"],
}

# Network interfaces per OS
INTERFACES: dict[str, list[str]] = {
    "linux": ["eth0", "eth1", "lo"],
    "windows": ["Ethernet0"],
    "snmp": ["ether1", "ether2"],
}

# Services to monitor per OS
SERVICES: dict[str, list[str]] = {
    "linux": ["sshd", "nginx", "cron"],
    "windows": ["TermService", "W32Time", "wuauserv"],
}

PARTITION_TOTAL_BYTES: int = 107_374_182_400  # 100 GiB
IFACE_CAPACITY_BPS: int = 1_000_000_000  # 1 Gbps

# Value ranges as fractions of capacity (lo, hi)
RANGE_DISK_HEALTHY = (0.20, 0.60)
RANGE_DISK_WARNING = (0.75, 0.85)
RANGE_DISK_CRITICAL = (0.92, 0.98)
RANGE_IFACE_HEALTHY = (0.01, 0.40)
RANGE_IFACE_SATURATED = (0.90, 0.99)
RANGE_IOPS: tuple[float, float] = (10.0, 800.0)
RANGE_INODE_FREE: tuple[float, float] = (10.0, 90.0)  # % free inodes
WALK_DELTA = 0.03  # max fraction change per cycle
