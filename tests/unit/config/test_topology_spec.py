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
