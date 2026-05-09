"""Source-agnostic host facts. Output of MonitoringSource."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class HostInterface:
    """One network interface attached to a monitored host."""

    name: str
    ip: str
    is_main: bool


@dataclass(frozen=True)
class HostItem:
    """One monitoring item (metric) on a host, addressable via ``ItemRef``."""

    item_id: str
    key: str
    units: str


@dataclass(frozen=True)
class RawHostFacts:
    """Source-agnostic snapshot of a host as the monitoring system knows it.
    NO topology decisions live here.

    `items` is populated lazily — fetch_hosts returns an empty list by default;
    topology rules call MonitoringSource.fetch_items() in batch when needed.
    """

    source: str
    host_id: str
    technical_name: str
    display_name: str
    interfaces: list[HostInterface] = field(default_factory=list)
    inventory: dict[str, str] = field(default_factory=dict)
    tags: dict[str, list[str]] = field(default_factory=dict)
    macros: dict[str, str] = field(default_factory=dict)
    groups: list[str] = field(default_factory=list)
    items: list[HostItem] = field(default_factory=list)
