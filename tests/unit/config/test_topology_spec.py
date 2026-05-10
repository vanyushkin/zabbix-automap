from __future__ import annotations

import pytest
from pydantic import ValidationError

from zabbix_automap.config.topology_spec import (
    CitySpec,
    ClientSpec,
    TopologySpec,
)


def test_minimal_spec_empty() -> None:
    spec = TopologySpec()
    assert spec.clients == []
    assert spec.shared == []


def test_client_spec_with_cities() -> None:
    spec = ClientSpec.model_validate(
        {
            "name": "acme",
            "cities": [
                {"location": "Russia", "city": "Moscow", "blocks": []},
            ],
        }
    )
    assert spec.name == "acme"
    assert len(spec.cities) == 1
    assert spec.cities[0].city == "Moscow"


def test_city_spec_with_router_block() -> None:
    """Verify the discriminated union dispatches RouterPrimitive correctly."""
    spec = CitySpec.model_validate(
        {
            "location": "Russia",
            "city": "Moscow",
            "blocks": [
                {"type": "router", "index": 0, "peer_cities": ["SPb"]},
            ],
        }
    )
    assert spec.blocks[0].type == "router"
    # The Pydantic discriminator will return a RouterPrimitive instance
    from zabbix_automap.contracts import RouterPrimitive

    assert isinstance(spec.blocks[0], RouterPrimitive)


def test_city_spec_with_hypervisor_cluster_block() -> None:
    spec = CitySpec.model_validate(
        {
            "location": "Russia",
            "city": "Moscow",
            "blocks": [
                {"type": "hypervisor_cluster", "mode": "large", "vms_per_subnet": 5},
            ],
        }
    )
    from zabbix_automap.contracts import HypervisorClusterPrimitive

    assert isinstance(spec.blocks[0], HypervisorClusterPrimitive)
    assert spec.blocks[0].mode == "large"


def test_city_spec_with_server_group_block() -> None:
    spec = CitySpec.model_validate(
        {
            "location": "Russia",
            "city": "Moscow",
            "blocks": [
                {"type": "server_group", "count": 3},
            ],
        }
    )
    from zabbix_automap.contracts import ServerGroupPrimitive

    assert isinstance(spec.blocks[0], ServerGroupPrimitive)
    assert spec.blocks[0].count == 3


def test_unknown_primitive_type_rejected() -> None:
    with pytest.raises(ValidationError):
        CitySpec.model_validate(
            {
                "location": "L",
                "city": "C",
                "blocks": [{"type": "something_unknown"}],
            }
        )


def test_full_topology_spec_with_clients_and_shared() -> None:
    spec = TopologySpec.model_validate(
        {
            "clients": [
                {
                    "name": "acme",
                    "cities": [
                        {
                            "location": "Russia",
                            "city": "Moscow",
                            "blocks": [
                                {"type": "router", "index": 0},
                                {"type": "server_group", "count": 5},
                            ],
                        },
                    ],
                },
            ],
            "shared": [
                {
                    "location": "Russia",
                    "city": "Moscow",
                    "blocks": [
                        {
                            "type": "hypervisor_cluster",
                            "mode": "shared",
                            "claimed_by": [
                                {"client": "acme", "unit_count": 2},
                                {"client": "globex", "unit_count": 3},
                            ],
                        },
                    ],
                },
            ],
        }
    )
    assert len(spec.clients) == 1
    assert spec.clients[0].name == "acme"
    assert len(spec.shared) == 1
    hyp_block = spec.shared[0].blocks[0]
    assert hyp_block.claimed_by is not None
    assert len(hyp_block.claimed_by) == 2
    assert hyp_block.claimed_by[0].client == "acme"


def test_peer_city_without_index_zero_router_rejected() -> None:
    """A RouterPrimitive that peers with a city which has no router(index=0)
    is a config error: the {$AUTOMAP_PEER} macro would point at a host that
    never gets created."""
    with pytest.raises(ValidationError, match="peer city must contain a RouterPrimitive"):
        TopologySpec.model_validate(
            {
                "clients": [
                    {
                        "name": "acme",
                        "cities": [
                            {
                                "location": "Russia",
                                "city": "Moscow",
                                "blocks": [
                                    {"type": "router", "index": 0, "peer_cities": ["SPb"]},
                                ],
                            },
                        ],
                    },
                ],
            }
        )


def test_peer_city_with_index_zero_router_in_shared_accepted() -> None:
    """The peer-city's router can live under either ``clients`` or ``shared``."""
    spec = TopologySpec.model_validate(
        {
            "clients": [
                {
                    "name": "acme",
                    "cities": [
                        {
                            "location": "Russia",
                            "city": "Moscow",
                            "blocks": [
                                {"type": "router", "index": 0, "peer_cities": ["Frankfurt"]},
                            ],
                        },
                    ],
                },
            ],
            "shared": [
                {
                    "location": "Germany",
                    "city": "Frankfurt",
                    "blocks": [{"type": "router", "index": 0}],
                },
            ],
        }
    )
    block = spec.clients[0].cities[0].blocks[0]
    from zabbix_automap.contracts import RouterPrimitive

    assert isinstance(block, RouterPrimitive)
    assert block.peer_cities == ["Frankfurt"]


def test_peer_city_with_only_non_zero_index_router_rejected() -> None:
    """A peer city with a router(index=1) but no router(index=0) is still
    invalid — the convention is that primary == index 0."""
    with pytest.raises(ValidationError, match="peer city must contain a RouterPrimitive"):
        TopologySpec.model_validate(
            {
                "shared": [
                    {
                        "location": "Russia",
                        "city": "Moscow",
                        "blocks": [
                            {"type": "router", "index": 0, "peer_cities": ["SPb"]},
                        ],
                    },
                    {
                        "location": "Russia",
                        "city": "SPb",
                        "blocks": [{"type": "router", "index": 1}],
                    },
                ],
            }
        )


def test_self_peering_resolves_to_own_router_zero() -> None:
    """A router that peers with its own city is fine as long as that city's
    router(index=0) exists — typically itself."""
    spec = TopologySpec.model_validate(
        {
            "shared": [
                {
                    "location": "Russia",
                    "city": "Moscow",
                    "blocks": [
                        {"type": "router", "index": 0, "peer_cities": ["Moscow"]},
                    ],
                },
            ],
        }
    )
    block = spec.shared[0].blocks[0]
    from zabbix_automap.contracts import RouterPrimitive

    assert isinstance(block, RouterPrimitive)
    assert block.peer_cities == ["Moscow"]


def test_hypervisor_cluster_subnet_count_exceeds_cap_rejected() -> None:
    """``subnet_count`` is bounded at the /16 third-octet capacity (256)."""
    with pytest.raises(ValidationError, match="less than or equal to 256"):
        CitySpec.model_validate(
            {
                "location": "L",
                "city": "C",
                "blocks": [
                    {"type": "hypervisor_cluster", "subnet_count": 257},
                ],
            }
        )


def test_hypervisor_cluster_subnet_count_at_cap_accepted() -> None:
    """``subnet_count == 256`` is the inclusive upper bound."""
    spec = CitySpec.model_validate(
        {
            "location": "L",
            "city": "C",
            "blocks": [
                {"type": "hypervisor_cluster", "subnet_count": 256},
            ],
        }
    )
    block = spec.blocks[0]
    from zabbix_automap.contracts import HypervisorClusterPrimitive

    assert isinstance(block, HypervisorClusterPrimitive)
    assert block.subnet_count == 256


def test_hypervisor_cluster_vms_per_subnet_exceeds_host_capacity_rejected() -> None:
    """A /24 has 254 usable host octets; ``vms_per_subnet`` is bounded by it."""
    with pytest.raises(ValidationError, match="less than or equal to 254"):
        CitySpec.model_validate(
            {
                "location": "L",
                "city": "C",
                "blocks": [
                    {"type": "hypervisor_cluster", "vms_per_subnet": 255},
                ],
            }
        )
