from __future__ import annotations

import pytest
from pydantic import ValidationError

from zabbix_automap.contracts.primitives import (
    ClientClaim,
    HypervisorClusterPrimitive,
    RouterPrimitive,
    ServerGroupPrimitive,
)


class TestClientClaim:
    def test_minimal(self) -> None:
        c = ClientClaim(client="acme")
        assert c.client == "acme"
        assert c.unit_count is None
        assert c.weight == 1.0

    def test_with_count(self) -> None:
        c = ClientClaim(client="acme", unit_count=3)
        assert c.unit_count == 3


class TestRouterPrimitive:
    def test_defaults(self) -> None:
        r = RouterPrimitive()
        assert r.type == "router"
        assert r.index == 0
        assert r.peer_cities == []
        assert r.os_type == "linux"
        assert r.networks == []
        assert r.claimed_by is None

    def test_explicit_values(self) -> None:
        r = RouterPrimitive(
            index=2, peer_cities=["Moscow"], os_type="snmp", networks=["10.0.0.0/24"]
        )
        assert r.index == 2
        assert r.os_type == "snmp"

    def test_invalid_os_type_rejected(self) -> None:
        with pytest.raises(ValidationError):
            RouterPrimitive.model_validate({"os_type": "bsd"})


class TestHypervisorClusterPrimitive:
    def test_defaults(self) -> None:
        h = HypervisorClusterPrimitive()
        assert h.type == "hypervisor_cluster"
        assert h.mode == "small"
        assert h.vms_per_subnet == 5
        assert h.hypervisor_count == 1
        assert h.internet_facing_vms == 1

    def test_with_claims(self) -> None:
        h = HypervisorClusterPrimitive(
            mode="shared",
            vms_per_subnet=5,
            claimed_by=[
                ClientClaim(client="acme", unit_count=2),
                ClientClaim(client="globex", unit_count=3),
            ],
        )
        assert h.claimed_by is not None
        assert len(h.claimed_by) == 2

    def test_invalid_mode_rejected(self) -> None:
        with pytest.raises(ValidationError):
            HypervisorClusterPrimitive.model_validate({"mode": "bogus"})


class TestServerGroupPrimitive:
    def test_required_count(self) -> None:
        s = ServerGroupPrimitive(count=10)
        assert s.count == 10
        assert s.role == "server"

    def test_count_required(self) -> None:
        with pytest.raises(ValidationError):
            ServerGroupPrimitive.model_validate({})

    def test_addressing_default_public(self) -> None:
        p = ServerGroupPrimitive(count=3)
        assert p.addressing == "public"
        assert p.vpn_localnet is None

    def test_addressing_explicit_private(self) -> None:
        p = ServerGroupPrimitive(
            count=2, addressing="private", vpn_localnet="office-net"
        )
        assert p.addressing == "private"
        assert p.vpn_localnet == "office-net"

    def test_invalid_addressing_rejected(self) -> None:
        with pytest.raises(ValidationError):
            ServerGroupPrimitive.model_validate({"count": 1, "addressing": "ipv6"})
