"""Topology vocabulary — declarative types shared by Generator and Builder.

Generator-side: PrimitiveFactory turns a primitive into hosts in monitoring.
Builder-side: TopologyRule detects/applies these primitive shapes.

Same vocabulary, two operations (create vs match).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field


class ClientClaim(BaseModel):
    """Optional claim of a shared resource by a specific client.

    For primitives with multiple sub-units (e.g., VMs in a cluster),
    `unit_count` distributes them across claimants.
    """

    client: str
    unit_count: int | None = None
    weight: float = 1.0


class TopologyPrimitive(BaseModel):
    """Base for all topology primitives in the canonical vocabulary."""

    type: str
    claimed_by: list[ClientClaim] | None = None


class RouterPrimitive(TopologyPrimitive):
    """Router host plus its peer-city wiring and serving networks."""

    type: Literal["router"] = "router"
    index: int = 0
    peer_cities: list[str] = Field(default_factory=list)
    os_type: Literal["linux", "snmp"] = "linux"
    networks: list[str] = Field(default_factory=list)


class HypervisorClusterPrimitive(TopologyPrimitive):
    """Hypervisor(s) plus a fan-out of VMs across one or more subnets."""

    type: Literal["hypervisor_cluster"] = "hypervisor_cluster"
    mode: Literal["small", "large", "shared"] = "small"
    vms_per_subnet: int = 5
    hypervisor_count: int = 1
    subnet_count: int = 1
    internet_facing_vms: int = 1


class ServerGroupPrimitive(TopologyPrimitive):
    """Group of N same-role servers with shared addressing/VPN-localnet wiring."""

    type: Literal["server_group"] = "server_group"
    count: int
    role: str = "server"
    addressing: Literal["public", "private"] = "public"
    vpn_localnet: str | None = None


TopologyPrimitiveUnion = Annotated[
    RouterPrimitive | HypervisorClusterPrimitive | ServerGroupPrimitive,
    Field(discriminator="type"),
]
