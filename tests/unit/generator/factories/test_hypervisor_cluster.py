from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from zabbix_automap.contracts import (
    ClientClaim,
    HypervisorClusterPrimitive,
    ServerGroupPrimitive,
)
from zabbix_automap.generator.factories import HypervisorClusterFactory
from zabbix_automap.generator.factories.base import (
    CreatedHost,
    GeneratorContext,
    PrimitiveFactory,
)


@dataclass
class _RecordingWriter:
    """Stub MonitoringHostWriter that records every call for assertions."""

    create_calls: list[dict[str, Any]] = field(default_factory=list)
    group_calls: list[str] = field(default_factory=list)

    def ensure_group(self, name: str) -> str:
        self.group_calls.append(name)
        return f"group:{name}"

    def create_host(
        self,
        *,
        hostname: str,
        visible_name: str,
        group_ids: list[str],
        inventory: dict[str, str],
        macros: dict[str, str],
        tag_prefix: str,
        ip: str,
        template_ids: list[str],
        tags: dict[str, list[str]] | None = None,
    ) -> str:
        self.create_calls.append(
            {
                "hostname": hostname,
                "visible_name": visible_name,
                "group_ids": group_ids,
                "inventory": inventory,
                "macros": macros,
                "tag_prefix": tag_prefix,
                "ip": ip,
                "template_ids": template_ids,
                "tags": tags,
            }
        )
        return f"host:{len(self.create_calls)}"


def _ctx(
    client: str | None = None, city: str = "Moscow"
) -> tuple[GeneratorContext, _RecordingWriter]:
    writer = _RecordingWriter()
    ctx = GeneratorContext(
        writer=writer,
        location="Russia",
        city=city,
        client=client,
        tag_prefix="automap-test",
    )
    return ctx, writer


def _hyp_calls(writer: _RecordingWriter) -> list[dict[str, Any]]:
    return [c for c in writer.create_calls if c["hostname"].startswith("hyp-")]


def _vm_calls(writer: _RecordingWriter) -> list[dict[str, Any]]:
    return [c for c in writer.create_calls if c["hostname"].startswith("vm-")]


# ----- Protocol & registration --------------------------------------------------


def test_hypervisor_cluster_factory_satisfies_protocol() -> None:
    assert isinstance(HypervisorClusterFactory(), PrimitiveFactory)


def test_hypervisor_cluster_factory_primitive_type() -> None:
    assert HypervisorClusterFactory.primitive_type is HypervisorClusterPrimitive


def test_hypervisor_cluster_factory_registered_in_factories_dict() -> None:
    from zabbix_automap.generator.factories import FACTORIES

    assert FACTORIES["hypervisor_cluster"] is HypervisorClusterFactory


def test_hypervisor_cluster_factory_rejects_wrong_primitive_type() -> None:
    ctx, _ = _ctx()
    wrong = ServerGroupPrimitive(count=1)

    with pytest.raises(TypeError, match="HypervisorClusterPrimitive"):
        HypervisorClusterFactory().generate(ctx, wrong)


def test_hypervisor_cluster_factory_returns_created_host_list() -> None:
    ctx, _ = _ctx()
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=2, internet_facing_vms=0)

    result = HypervisorClusterFactory().generate(ctx, primitive)

    assert all(isinstance(h, CreatedHost) for h in result)
    assert len(result) == 3  # 1 hyp + 2 VMs


# ----- Mode: small --------------------------------------------------------------


def test_small_mode_creates_one_hyp_and_n_vms() -> None:
    ctx, writer = _ctx()
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=4, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    assert len(_hyp_calls(writer)) == 1
    assert len(_vm_calls(writer)) == 4


def test_small_mode_hostname_patterns() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=3, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    assert _hyp_calls(writer)[0]["hostname"] == "hyp-mos-00"
    vm_names = [c["hostname"] for c in _vm_calls(writer)]
    assert vm_names == ["vm-mos-00-00", "vm-mos-00-01", "vm-mos-00-02"]


def test_small_mode_all_vms_share_one_subnet() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=3, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    networks = {c["inventory"]["host_networks"] for c in _vm_calls(writer)}
    assert len(networks) == 1
    only = next(iter(networks))
    assert "/" in only
    assert "," not in only  # exactly one CIDR


def test_small_mode_hyp_host_networks_matches_subnet() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=2, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    hyp = _hyp_calls(writer)[0]
    vm = _vm_calls(writer)[0]
    assert hyp["inventory"]["host_networks"] == vm["inventory"]["host_networks"]


# ----- Mode: large --------------------------------------------------------------


def test_large_mode_creates_two_hyps_and_distributed_vms() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = HypervisorClusterPrimitive(mode="large", vms_per_subnet=4, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    assert len(_hyp_calls(writer)) == 2
    assert len(_vm_calls(writer)) == 4
    hyp_names = sorted(c["hostname"] for c in _hyp_calls(writer))
    assert hyp_names == ["hyp-mos-00", "hyp-mos-01"]


def test_large_mode_each_hyp_has_own_subnet() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = HypervisorClusterPrimitive(mode="large", vms_per_subnet=4, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    hyp_subnets = [c["inventory"]["host_networks"] for c in _hyp_calls(writer)]
    assert len(set(hyp_subnets)) == 2  # distinct subnets


def test_large_mode_vms_distributed_evenly_between_hyps() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = HypervisorClusterPrimitive(mode="large", vms_per_subnet=4, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    parents = [c["tags"]["automap.parent_cluster"][0] for c in _vm_calls(writer)]
    counts = {name: parents.count(name) for name in set(parents)}
    assert counts == {"hyp-mos-00": 2, "hyp-mos-01": 2}


def test_large_mode_odd_vms_first_hyp_gets_extra() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = HypervisorClusterPrimitive(mode="large", vms_per_subnet=5, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    parents = [c["tags"]["automap.parent_cluster"][0] for c in _vm_calls(writer)]
    counts = {name: parents.count(name) for name in set(parents)}
    assert counts == {"hyp-mos-00": 3, "hyp-mos-01": 2}


# ----- Mode: shared -------------------------------------------------------------


def test_shared_mode_creates_one_hyp_and_grid_of_vms() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = HypervisorClusterPrimitive(
        mode="shared",
        vms_per_subnet=3,
        subnet_count=4,
        internet_facing_vms=0,
    )

    HypervisorClusterFactory().generate(ctx, primitive)

    assert len(_hyp_calls(writer)) == 1
    assert len(_vm_calls(writer)) == 12


def test_shared_mode_distinct_subnets_per_subnet_count() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = HypervisorClusterPrimitive(
        mode="shared",
        vms_per_subnet=2,
        subnet_count=3,
        internet_facing_vms=0,
    )

    HypervisorClusterFactory().generate(ctx, primitive)

    vm_subnets = {c["inventory"]["host_networks"] for c in _vm_calls(writer)}
    assert len(vm_subnets) == 3


def test_shared_mode_hyp_host_networks_joins_all_subnets() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = HypervisorClusterPrimitive(
        mode="shared",
        vms_per_subnet=1,
        subnet_count=3,
        internet_facing_vms=0,
    )

    HypervisorClusterFactory().generate(ctx, primitive)

    hyp_networks = _hyp_calls(writer)[0]["inventory"]["host_networks"]
    assert hyp_networks.count(",") == 2  # 3 CIDRs → 2 commas
    parts = hyp_networks.split(",")
    assert len(parts) == 3
    assert all("/" in p for p in parts)


# ----- Tags ---------------------------------------------------------------------


def test_hyp_has_automap_primitive_hypervisor_tag() -> None:
    ctx, writer = _ctx()
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=1, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    assert _hyp_calls(writer)[0]["tags"]["automap.primitive"] == ["hypervisor"]


def test_vm_has_automap_primitive_vm_tag() -> None:
    ctx, writer = _ctx()
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=2, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    for call in _vm_calls(writer):
        assert call["tags"]["automap.primitive"] == ["vm"]


def test_hyp_has_cluster_id_tag_matching_hostname() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = HypervisorClusterPrimitive(mode="large", vms_per_subnet=2, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    for call in _hyp_calls(writer):
        assert call["tags"]["automap.cluster_id"] == [call["hostname"]]


def test_vm_has_parent_cluster_tag_pointing_to_hyp() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=2, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    for call in _vm_calls(writer):
        assert call["tags"]["automap.parent_cluster"] == ["hyp-mos-00"]


def test_internet_facing_tag_on_first_n_vms_only() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=5, internet_facing_vms=2)

    HypervisorClusterFactory().generate(ctx, primitive)

    vms = _vm_calls(writer)
    assert vms[0]["tags"]["automap.internet_facing"] == ["true"]
    assert vms[1]["tags"]["automap.internet_facing"] == ["true"]
    for vm in vms[2:]:
        assert "automap.internet_facing" not in vm["tags"]


def test_internet_facing_zero_means_no_tag() -> None:
    ctx, writer = _ctx(city="Moscow")
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=3, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    for vm in _vm_calls(writer):
        assert "automap.internet_facing" not in vm["tags"]


# ----- claimed_by ---------------------------------------------------------------


def test_claimed_by_hyp_gets_multivalued_client_tag() -> None:
    ctx, writer = _ctx()
    primitive = HypervisorClusterPrimitive(
        mode="small",
        vms_per_subnet=4,
        internet_facing_vms=0,
        claimed_by=[
            ClientClaim(client="acme", unit_count=2),
            ClientClaim(client="beta", unit_count=2),
        ],
    )

    HypervisorClusterFactory().generate(ctx, primitive)

    assert _hyp_calls(writer)[0]["tags"]["client"] == ["acme", "beta"]


def test_claimed_by_distributes_vms_by_unit_count() -> None:
    ctx, writer = _ctx()
    primitive = HypervisorClusterPrimitive(
        mode="small",
        vms_per_subnet=5,
        internet_facing_vms=0,
        claimed_by=[
            ClientClaim(client="acme", unit_count=2),
            ClientClaim(client="beta", unit_count=3),
        ],
    )

    HypervisorClusterFactory().generate(ctx, primitive)

    clients = [c["tags"]["client"] for c in _vm_calls(writer)]
    assert clients == [["acme"], ["acme"], ["beta"], ["beta"], ["beta"]]


def test_claimed_by_overrides_ctx_client() -> None:
    ctx, writer = _ctx(client="ignored")
    primitive = HypervisorClusterPrimitive(
        mode="small",
        vms_per_subnet=2,
        internet_facing_vms=0,
        claimed_by=[ClientClaim(client="acme", unit_count=2)],
    )

    HypervisorClusterFactory().generate(ctx, primitive)

    assert _hyp_calls(writer)[0]["tags"]["client"] == ["acme"]
    for vm in _vm_calls(writer):
        assert vm["tags"]["client"] == ["acme"]


# ----- ctx.client simple --------------------------------------------------------


def test_ctx_client_set_no_claims_single_client_tag() -> None:
    ctx, writer = _ctx(client="acme")
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=2, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    assert _hyp_calls(writer)[0]["tags"]["client"] == ["acme"]
    for vm in _vm_calls(writer):
        assert vm["tags"]["client"] == ["acme"]


def test_ctx_client_none_no_claims_no_client_tag() -> None:
    ctx, writer = _ctx(client=None)
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=2, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    assert "client" not in _hyp_calls(writer)[0]["tags"]
    for vm in _vm_calls(writer):
        assert "client" not in vm["tags"]


# ----- groups, macros, templates ------------------------------------------------


def test_hyp_uses_hypervisors_group() -> None:
    ctx, writer = _ctx()
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=1, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    assert "Hypervisors" in writer.group_calls
    assert _hyp_calls(writer)[0]["group_ids"] == ["group:Hypervisors"]


def test_vms_use_servers_group() -> None:
    ctx, writer = _ctx()
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=2, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    assert "Servers" in writer.group_calls
    for vm in _vm_calls(writer):
        assert vm["group_ids"] == ["group:Servers"]


def test_hyp_macros_include_link_if_and_link_lan_if() -> None:
    ctx, writer = _ctx()
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=1, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    assert _hyp_calls(writer)[0]["macros"] == {
        "{$LINK_IF}": "eth0",
        "{$LINK_LAN_IF}": "eth1",
        "{$AUTOMAP_HOST_IF}": "eth0",
    }


def test_vm_macros_include_link_if_only() -> None:
    ctx, writer = _ctx()
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=2, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    for vm in _vm_calls(writer):
        assert vm["macros"] == {"{$LINK_IF}": "eth0", "{$AUTOMAP_HOST_IF}": "eth0"}


def test_template_ids_empty_for_all_hosts() -> None:
    ctx, writer = _ctx()
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=2, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    for call in writer.create_calls:
        assert call["template_ids"] == []


def test_hyp_inventory_type_is_hypervisor() -> None:
    ctx, writer = _ctx()
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=1, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    assert _hyp_calls(writer)[0]["inventory"]["type"] == "hypervisor"


def test_vm_inventory_type_is_vm() -> None:
    ctx, writer = _ctx()
    primitive = HypervisorClusterPrimitive(mode="small", vms_per_subnet=2, internet_facing_vms=0)

    HypervisorClusterFactory().generate(ctx, primitive)

    for vm in _vm_calls(writer):
        assert vm["inventory"]["type"] == "vm"
