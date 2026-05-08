from __future__ import annotations

from collections.abc import Iterator

import pytest
from pydantic import BaseModel

from tests.fixtures.enriched_hosts import build_enriched
from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    NodeType,
    TopologyTree,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.initial_placement import (
    InitialPlacementParams,
    InitialPlacementRule,
)


def _empty_ctx(hosts: list[EnrichedHost]) -> TopologyContext:
    tree = TopologyTree(
        root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
    )
    return TopologyContext(hosts=hosts, tree=tree)


def test_protocol_attrs() -> None:
    rule = InitialPlacementRule()
    assert rule.name == "initial_placement"
    assert rule.priority == 0
    assert "container" in rule.description.lower() or "place" in rule.description.lower()


def test_applies_to_empty_hosts_returns_false() -> None:
    rule = InitialPlacementRule()
    assert rule.applies_to([]) is False


def test_applies_to_nonempty_returns_true() -> None:
    rule = InitialPlacementRule()
    assert rule.applies_to([build_enriched()])


def test_places_host_in_default_path() -> None:
    """Default path is location/city/role; host with all 3 fields placed
    in 3-level container hierarchy."""
    host = build_enriched(
        host_id="42",
        technical_name="vm-mos-00",
        location="Russia",
        city="Moscow",
        role="server",
    )
    ctx = _empty_ctx([host])

    InitialPlacementRule().execute(ctx, InitialPlacementParams())

    russia = ctx.get_node("root/Russia")
    assert russia is not None
    assert russia.node_type == NodeType.CONTAINER

    moscow = ctx.get_node("root/Russia/Moscow")
    assert moscow is not None

    server_container = ctx.get_node("root/Russia/Moscow/server")
    assert server_container is not None

    host_node = ctx.get_node("host:42")
    assert host_node is not None
    assert host_node.node_type == NodeType.HOST
    assert host_node in server_container.children


def test_router_gets_gateway_node_type() -> None:
    host = build_enriched(
        host_id="1",
        technical_name="router-mos",
        role="router",
        location="Russia",
        city="Moscow",
    )
    ctx = _empty_ctx([host])

    InitialPlacementRule().execute(ctx, InitialPlacementParams())

    node = ctx.get_node("host:1")
    assert node is not None
    assert node.node_type == NodeType.GATEWAY


def test_label_includes_main_ip() -> None:
    host = build_enriched(
        host_id="1",
        technical_name="vm-mos-00",
        location="Russia",
        city="Moscow",
        role="server",
    )
    ctx = _empty_ctx([host])

    InitialPlacementRule().execute(ctx, InitialPlacementParams())

    node = ctx.get_node("host:1")
    assert node is not None
    assert "10.0.0.1" in node.label
    assert "vm-mos-00" in node.label


def test_missing_field_uses_fallback_label() -> None:
    host = build_enriched(
        host_id="1",
        technical_name="orphan",
        location=None,
        city=None,
        role=None,
    )
    ctx = _empty_ctx([host])

    InitialPlacementRule().execute(ctx, InitialPlacementParams())

    unknown_l1 = ctx.get_node("root/Unknown")
    assert unknown_l1 is not None
    assert unknown_l1.node_type == NodeType.CONTAINER


def test_fallback_to_parent_skips_level() -> None:
    host = build_enriched(
        host_id="1",
        location="Russia",
        city=None,
        role="server",
    )
    ctx = _empty_ctx([host])

    InitialPlacementRule().execute(
        ctx,
        InitialPlacementParams(fallback_to_parent_fields=["city"]),
    )

    server_container = ctx.get_node("root/Russia/server")
    assert server_container is not None

    host_node = ctx.get_node("host:1")
    assert host_node is not None
    assert host_node in server_container.children


def test_records_active_rule_in_provenance() -> None:
    host = build_enriched(host_id="1", location="Russia", city="Moscow", role="server")
    ctx = _empty_ctx([host])

    rule = InitialPlacementRule()
    with ctx.rule(rule.name):
        rule.execute(ctx, InitialPlacementParams())

    russia = ctx.get_node("root/Russia")
    assert russia is not None
    assert "initial_placement" in russia.metadata.applied_rules

    host_node = ctx.get_node("host:1")
    assert host_node is not None
    assert "initial_placement" in host_node.metadata.applied_rules


def test_rejects_wrong_params_type() -> None:
    class WrongParams(BaseModel):
        x: int = 0

    host = build_enriched(host_id="1")
    ctx = _empty_ctx([host])
    with pytest.raises(TypeError, match="InitialPlacementParams"):
        InitialPlacementRule().execute(ctx, WrongParams())


def test_custom_grouping_field_path() -> None:
    host = build_enriched(
        host_id="1",
        location="Russia",
        city="Moscow",
        role="server",
    )
    ctx = _empty_ctx([host])

    InitialPlacementRule().execute(
        ctx,
        InitialPlacementParams(grouping_field_path=["city", "role"]),
    )

    moscow = ctx.get_node("root/Moscow")
    assert moscow is not None
    server = ctx.get_node("root/Moscow/server")
    assert server is not None
    assert ctx.get_node("root/Russia") is None


def test_rule_registered_in_registry() -> None:
    from zabbix_automap.topology.rules import RULES

    assert "initial_placement" in RULES
    assert RULES["initial_placement"].rule_cls is InitialPlacementRule


def test_params_rejects_unknown_grouping_field() -> None:
    """Typo in grouping_field_path is caught at config-load time."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="Unknown EnrichedHost field"):
        InitialPlacementParams(grouping_field_path=["citi"])  # typo


def test_params_rejects_unknown_fallback_field() -> None:
    """Typo in fallback_to_parent_fields is caught at config-load time."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        InitialPlacementParams(fallback_to_parent_fields=["wrong_field"])


def test_params_accepts_all_known_fields() -> None:
    """All known EnrichedHost semantic fields are accepted by the validator."""
    p = InitialPlacementParams(
        grouping_field_path=["location", "city", "role", "segment"],
        fallback_to_parent_fields=["segment"],
    )
    assert p.grouping_field_path == ["location", "city", "role", "segment"]


def test_flatten_role_containers_attaches_router_to_city_directly() -> None:
    """Routers (role in flatten_role_containers) skip the role-level container."""
    from tests.fixtures.enriched_hosts import build_enriched
    from zabbix_automap.contracts import HierarchyNode, NodeType, TopologyTree
    from zabbix_automap.topology.context import TopologyContext
    from zabbix_automap.topology.rules.initial_placement import (
        InitialPlacementParams,
        InitialPlacementRule,
    )

    router = build_enriched(
        host_id="1",
        technical_name="r-mos",
        role="router",
        location="Russia",
        city="Moscow",
    )
    tree = TopologyTree(
        root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
    )
    ctx = TopologyContext(hosts=[router], tree=tree)

    InitialPlacementRule().execute(
        ctx,
        InitialPlacementParams(
            grouping_field_path=["location", "city", "role"],
            flatten_role_containers=["router"],
        ),
    )

    russia = next(c for c in ctx.tree.root.children if "Russia" in c.id)
    moscow = next(c for c in russia.children if "Moscow" in c.id)
    children_ids = [c.id for c in moscow.children]
    assert "host:1" in children_ids
    role_containers = [c for c in moscow.children if c.node_type == NodeType.CONTAINER]
    assert all("router" not in c.label for c in role_containers)


def test_gateway_role_uses_geometry_hint_right() -> None:
    """Gateway hosts get geometry_hint='right' (not 'bottom')."""
    from tests.fixtures.enriched_hosts import build_enriched
    from zabbix_automap.contracts import HierarchyNode, NodeType, TopologyTree
    from zabbix_automap.topology.context import TopologyContext
    from zabbix_automap.topology.rules.initial_placement import (
        InitialPlacementParams,
        InitialPlacementRule,
    )

    def _walk(node: HierarchyNode) -> Iterator[HierarchyNode]:
        yield node
        for c in node.children:
            yield from _walk(c)

    router = build_enriched(host_id="1", role="router", location="L", city="C")
    tree = TopologyTree(root=HierarchyNode(id="root", label="x", node_type=NodeType.CONTAINER))
    ctx = TopologyContext(hosts=[router], tree=tree)

    InitialPlacementRule().execute(
        ctx,
        InitialPlacementParams(flatten_role_containers=["router"]),
    )

    found = [n for n in _walk(ctx.tree.root) if n.id == "host:1"]
    assert found, "router host node missing"
    assert found[0].metadata.geometry_hint == "right"


class TestKindStamping:
    def test_initial_placement_stamps_kind_per_grouping_field(self) -> None:
        host = build_enriched(
            host_id="42",
            location="EU",
            city="Moscow",
            role="vm",
        )
        ctx = _empty_ctx([host])
        rule = InitialPlacementRule()
        params = InitialPlacementParams(grouping_field_path=["location", "city", "role"])
        with ctx.rule(rule.name):
            rule.execute(ctx, params)
        eu = ctx.get_node("root/EU")
        assert eu is not None and eu.metadata.kind == "location"
        moscow = ctx.get_node("root/EU/Moscow")
        assert moscow is not None and moscow.metadata.kind == "city"
        vm_role = ctx.get_node("root/EU/Moscow/vm")
        assert vm_role is not None and vm_role.metadata.kind == "role"
