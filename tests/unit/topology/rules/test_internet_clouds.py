"""Unit tests for the internet.clouds rule (Task 4.7)."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from tests.fixtures.enriched_hosts import build_enriched
from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    LabelPlacement,
    NodeType,
    TopologyTree,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.rules.initial_placement import (
    InitialPlacementParams,
    InitialPlacementRule,
)
from zabbix_automap.topology.rules.internet_clouds import (
    InternetCloudsParams,
    InternetCloudsRule,
)


def _empty_ctx(hosts: list[EnrichedHost]) -> TopologyContext:
    tree = TopologyTree(
        root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
    )
    return TopologyContext(hosts=hosts, tree=tree)


def _setup_with_prior_rules(hosts: list[EnrichedHost]) -> TopologyContext:
    """Run initial_placement first so the host nodes exist before
    internet.clouds attaches sibling cloud nodes to them."""
    ctx = _empty_ctx(hosts)
    with ctx.rule("initial_placement"):
        InitialPlacementRule().execute(ctx, InitialPlacementParams())
    return ctx


def test_protocol_attrs() -> None:
    rule = InternetCloudsRule()
    assert rule.name == "internet.clouds"
    assert rule.priority == 200
    assert rule.description


def test_applies_to_when_router_present() -> None:
    rule = InternetCloudsRule()
    assert rule.applies_to([build_enriched(role="router")]) is True


def test_applies_to_when_hypervisor_present() -> None:
    rule = InternetCloudsRule()
    assert rule.applies_to([build_enriched(role="hypervisor")]) is True


def test_applies_to_when_internet_facing_present() -> None:
    rule = InternetCloudsRule()
    host = build_enriched(role="server", extras={"internet_facing": "true"})
    assert rule.applies_to([host]) is True


def test_applies_to_skips_when_no_candidates() -> None:
    rule = InternetCloudsRule()
    assert rule.applies_to([build_enriched(role="server")]) is False


def test_creates_cloud_and_link_for_gateway() -> None:
    """A gateway (router) gets a sibling Internet cloud node + link with LINK_LINE label."""
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_prior_rules([router])

    InternetCloudsRule().execute(ctx, InternetCloudsParams())

    cloud = ctx.get_node("internet:100")
    assert cloud is not None
    assert cloud.label == "Internet"
    assert cloud.node_type == NodeType.INTERNET

    assert len(ctx.tree.links) == 1
    link = ctx.tree.links[0]
    assert link.source_id == "host:100"
    assert link.target_id == "internet:100"
    assert link.label_placement == LabelPlacement.LINK_LINE
    assert link.in_metric is None
    assert link.out_metric is None


def test_creates_cloud_and_link_for_hypervisor() -> None:
    """A hypervisor gets a sibling Internet cloud + link with NODE label placement."""
    hyp = build_enriched(
        host_id="200",
        location="Russia",
        city="Moscow",
        role="hypervisor",
        networks=["10.0.0.0/24"],
    )
    ctx = _setup_with_prior_rules([hyp])

    InternetCloudsRule().execute(ctx, InternetCloudsParams())

    cloud = ctx.get_node("internet:200")
    assert cloud is not None
    assert cloud.node_type == NodeType.INTERNET

    assert len(ctx.tree.links) == 1
    link = ctx.tree.links[0]
    assert link.source_id == "host:200"
    assert link.target_id == "internet:200"
    assert link.label_placement == LabelPlacement.NODE


def test_creates_cloud_and_link_for_internet_facing_extras() -> None:
    """Non-gateway/non-hypervisor host with extras['internet_facing']='true' gets a cloud."""
    host = build_enriched(
        host_id="300",
        location="Russia",
        city="Moscow",
        role="server",
        extras={"internet_facing": "true"},
    )
    ctx = _setup_with_prior_rules([host])

    InternetCloudsRule().execute(ctx, InternetCloudsParams())

    cloud = ctx.get_node("internet:300")
    assert cloud is not None
    assert cloud.node_type == NodeType.INTERNET

    assert len(ctx.tree.links) == 1
    link = ctx.tree.links[0]
    assert link.source_id == "host:300"
    assert link.target_id == "internet:300"
    assert link.label_placement == LabelPlacement.NODE


def test_plain_server_not_touched() -> None:
    """A plain server with no internet_facing marker gets no cloud and no link."""
    server = build_enriched(
        host_id="50",
        location="Russia",
        city="Moscow",
        role="server",
    )
    ctx = _setup_with_prior_rules([server])

    InternetCloudsRule().execute(ctx, InternetCloudsParams())

    assert ctx.get_node("internet:50") is None
    assert ctx.tree.links == []


def test_cloud_is_sibling_of_host() -> None:
    """The created cloud must share its parent with the host node."""
    router = build_enriched(
        host_id="100",
        location="Russia",
        city="Moscow",
        role="router",
    )
    ctx = _setup_with_prior_rules([router])

    InternetCloudsRule().execute(ctx, InternetCloudsParams())

    host_parent = ctx.parent_of("host:100")
    cloud_parent = ctx.parent_of("internet:100")
    assert host_parent is not None
    assert cloud_parent is not None
    assert host_parent.id == cloud_parent.id


def test_multiple_gateways_get_distinct_clouds() -> None:
    """Each gateway host gets its own distinct cloud + link."""
    r1 = build_enriched(host_id="1", location="Russia", city="Moscow", role="router")
    r2 = build_enriched(host_id="2", location="Russia", city="SPb", role="router")
    ctx = _setup_with_prior_rules([r1, r2])

    InternetCloudsRule().execute(ctx, InternetCloudsParams())

    assert ctx.get_node("internet:1") is not None
    assert ctx.get_node("internet:2") is not None
    assert len(ctx.tree.links) == 2
    sources = sorted(link.source_id for link in ctx.tree.links)
    targets = sorted(link.target_id for link in ctx.tree.links)
    assert sources == ["host:1", "host:2"]
    assert targets == ["internet:1", "internet:2"]


def test_records_active_rule_in_provenance() -> None:
    router = build_enriched(host_id="100", location="Russia", city="Moscow", role="router")
    ctx = _setup_with_prior_rules([router])

    rule = InternetCloudsRule()
    with ctx.rule(rule.name):
        rule.execute(ctx, InternetCloudsParams())

    cloud = ctx.get_node("internet:100")
    assert cloud is not None
    assert "internet.clouds" in cloud.metadata.applied_rules
    assert ctx.tree.links[0].applied_rules == ["internet.clouds"]


def test_rejects_wrong_params_type() -> None:
    class Wrong(BaseModel):
        pass

    rule = InternetCloudsRule()
    ctx = _empty_ctx([])
    with pytest.raises(TypeError, match="InternetCloudsParams"):
        rule.execute(ctx, Wrong())


def test_custom_truthy_values_case_insensitive() -> None:
    """Even with a lowercase truthy list, an upper-case extras value matches."""
    host = build_enriched(
        host_id="42",
        location="Russia",
        city="Moscow",
        role="server",
        extras={"internet_facing": "TRUE"},
    )
    ctx = _setup_with_prior_rules([host])

    InternetCloudsRule().execute(ctx, InternetCloudsParams(internet_facing_truthy_values=["true"]))

    assert ctx.get_node("internet:42") is not None
    assert len(ctx.tree.links) == 1


def test_rule_registered_in_registry() -> None:
    from zabbix_automap.topology.rules import RULES

    assert "internet.clouds" in RULES
    assert RULES["internet.clouds"].rule_cls is InternetCloudsRule


class TestInternetCloudKind:
    def test_internet_cloud_kind(self) -> None:
        router = build_enriched(
            host_id="100",
            location="Russia",
            city="Moscow",
            role="router",
        )
        ctx = _setup_with_prior_rules([router])
        rule = InternetCloudsRule()
        with ctx.rule(rule.name):
            rule.execute(ctx, InternetCloudsParams())
        cloud = next(n for n in ctx.find_nodes() if n.metadata.kind == "internet_cloud")
        assert cloud.node_type.value == "internet"
