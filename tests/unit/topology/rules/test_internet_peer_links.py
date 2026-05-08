"""Unit tests for the internet.peer_links rule (Task 4.8)."""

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
from zabbix_automap.topology.rules.internet_peer_links import (
    InternetPeerLinksParams,
    InternetPeerLinksRule,
)


def _empty_ctx(hosts: list[EnrichedHost]) -> TopologyContext:
    tree = TopologyTree(
        root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
    )
    return TopologyContext(hosts=hosts, tree=tree)


def _setup_with_prior_rules(hosts: list[EnrichedHost]) -> TopologyContext:
    """Run initial_placement + internet.clouds first so host nodes and
    Internet cloud siblings exist before internet.peer_links runs."""
    ctx = _empty_ctx(hosts)
    with ctx.rule("initial_placement"):
        InitialPlacementRule().execute(ctx, InitialPlacementParams())
    with ctx.rule("internet.clouds"):
        InternetCloudsRule().execute(ctx, InternetCloudsParams())
    return ctx


def test_protocol_attrs() -> None:
    rule = InternetPeerLinksRule()
    assert rule.name == "internet.peer_links"
    assert rule.priority == 210
    assert rule.description


def test_applies_to_when_router_with_peers_present() -> None:
    rule = InternetPeerLinksRule()
    a = build_enriched(host_id="1", technical_name="router-a", role="router", peers=["router-b"])
    assert rule.applies_to([a]) is True


def test_applies_to_false_when_no_router_has_peers() -> None:
    rule = InternetPeerLinksRule()
    # Router but no peers
    r = build_enriched(host_id="1", technical_name="router-a", role="router")
    # Server with peers (not a router)
    s = build_enriched(host_id="2", technical_name="srv-a", role="server", peers=["router-a"])
    assert rule.applies_to([r, s]) is False


def test_creates_link_between_two_peer_clouds() -> None:
    """Two routers in different cities; rule adds 1 link between their :wan clouds."""
    a = build_enriched(
        host_id="1",
        technical_name="router-a",
        location="Russia",
        city="Moscow",
        role="router",
        peers=["router-b"],
    )
    b = build_enriched(
        host_id="2",
        technical_name="router-b",
        location="Russia",
        city="SPb",
        role="router",
    )
    ctx = _setup_with_prior_rules([a, b])
    links_before = len(ctx.tree.links)

    InternetPeerLinksRule().execute(ctx, InternetPeerLinksParams())

    new_links = ctx.tree.links[links_before:]
    assert len(new_links) == 1
    link = new_links[0]
    endpoints = {link.source_id, link.target_id}
    assert endpoints == {"internet:Moscow:wan", "internet:SPb:wan"}
    assert link.label_placement == LabelPlacement.NONE
    assert link.in_metric is None
    assert link.out_metric is None


def test_deduplicates_bidirectional_peers() -> None:
    """A lists B AND B lists A — only ONE peer-cloud link is created."""
    a = build_enriched(
        host_id="1",
        technical_name="router-a",
        location="Russia",
        city="Moscow",
        role="router",
        peers=["router-b"],
    )
    b = build_enriched(
        host_id="2",
        technical_name="router-b",
        location="Russia",
        city="SPb",
        role="router",
        peers=["router-a"],
    )
    ctx = _setup_with_prior_rules([a, b])
    links_before = len(ctx.tree.links)

    InternetPeerLinksRule().execute(ctx, InternetPeerLinksParams())

    new_links = ctx.tree.links[links_before:]
    assert len(new_links) == 1


def test_skips_when_peer_not_in_dataset() -> None:
    """A lists 'router-missing' that doesn't exist → no peer link added."""
    a = build_enriched(
        host_id="1",
        technical_name="router-a",
        location="Russia",
        city="Moscow",
        role="router",
        peers=["router-missing"],
    )
    ctx = _setup_with_prior_rules([a])
    links_before = len(ctx.tree.links)

    InternetPeerLinksRule().execute(ctx, InternetPeerLinksParams())

    new_links = ctx.tree.links[links_before:]
    assert new_links == []


def test_skips_when_peer_cloud_does_not_exist() -> None:
    """A lists B (a server in a different city); B has no :wan cloud → no peer link.

    The peer lookup resolves the peer's city-level :wan cloud. A server in a city
    with no router has no :wan cloud, so the link is skipped.
    """
    a = build_enriched(
        host_id="1",
        technical_name="router-a",
        location="Russia",
        city="Moscow",
        role="router",
        peers=["srv-b"],
    )
    b = build_enriched(
        host_id="2",
        technical_name="srv-b",
        location="Russia",
        city="Novosibirsk",
        role="server",
    )
    ctx = _setup_with_prior_rules([a, b])
    assert ctx.get_node("internet:Novosibirsk:wan") is None
    links_before = len(ctx.tree.links)

    InternetPeerLinksRule().execute(ctx, InternetPeerLinksParams())

    new_links = ctx.tree.links[links_before:]
    assert new_links == []


def test_skips_self_peer() -> None:
    """A router that lists itself as a peer must not create a self-link."""
    a = build_enriched(
        host_id="1",
        technical_name="router-a",
        location="Russia",
        city="Moscow",
        role="router",
        peers=["router-a"],
    )
    ctx = _setup_with_prior_rules([a])
    links_before = len(ctx.tree.links)

    InternetPeerLinksRule().execute(ctx, InternetPeerLinksParams())

    new_links = ctx.tree.links[links_before:]
    assert new_links == []


def test_records_active_rule_in_provenance() -> None:
    a = build_enriched(
        host_id="1",
        technical_name="router-a",
        location="Russia",
        city="Moscow",
        role="router",
        peers=["router-b"],
    )
    b = build_enriched(
        host_id="2",
        technical_name="router-b",
        location="Russia",
        city="SPb",
        role="router",
    )
    ctx = _setup_with_prior_rules([a, b])
    links_before = len(ctx.tree.links)

    rule = InternetPeerLinksRule()
    with ctx.rule(rule.name):
        rule.execute(ctx, InternetPeerLinksParams())

    new_links = ctx.tree.links[links_before:]
    assert len(new_links) == 1
    assert new_links[0].applied_rules == ["internet.peer_links"]


def test_rejects_wrong_params_type() -> None:
    class Wrong(BaseModel):
        pass

    rule = InternetPeerLinksRule()
    ctx = _empty_ctx([])
    with pytest.raises(TypeError, match="InternetPeerLinksParams"):
        rule.execute(ctx, Wrong())


def test_custom_gateway_role() -> None:
    """A non-default gateway_role still drives peer linking when matched."""
    a = build_enriched(
        host_id="1",
        technical_name="edge-a",
        location="Russia",
        city="Moscow",
        role="edge",
        peers=["edge-b"],
    )
    b = build_enriched(
        host_id="2",
        technical_name="edge-b",
        location="Russia",
        city="SPb",
        role="edge",
    )
    # Default internet.clouds rule wires clouds for "router"; here we need the
    # "edge"-roled hosts to also have clouds, so bridge them via the rule's
    # gateway_role override.
    ctx = _empty_ctx([a, b])
    with ctx.rule("initial_placement"):
        InitialPlacementRule().execute(ctx, InitialPlacementParams())
    with ctx.rule("internet.clouds"):
        InternetCloudsRule().execute(ctx, InternetCloudsParams(gateway_role="edge"))
    links_before = len(ctx.tree.links)

    InternetPeerLinksRule().execute(ctx, InternetPeerLinksParams(gateway_role="edge"))

    new_links = ctx.tree.links[links_before:]
    assert len(new_links) == 1
    endpoints = {new_links[0].source_id, new_links[0].target_id}
    assert endpoints == {"internet:Moscow:wan", "internet:SPb:wan"}


def test_multiple_peers_per_host() -> None:
    """A router with peers [B, C] creates 2 distinct peer-cloud links."""
    a = build_enriched(
        host_id="1",
        technical_name="router-a",
        location="Russia",
        city="Moscow",
        role="router",
        peers=["router-b", "router-c"],
    )
    b = build_enriched(
        host_id="2",
        technical_name="router-b",
        location="Russia",
        city="SPb",
        role="router",
    )
    c = build_enriched(
        host_id="3",
        technical_name="router-c",
        location="Russia",
        city="Kazan",
        role="router",
    )
    ctx = _setup_with_prior_rules([a, b, c])
    links_before = len(ctx.tree.links)

    InternetPeerLinksRule().execute(ctx, InternetPeerLinksParams())

    new_links = ctx.tree.links[links_before:]
    assert len(new_links) == 2
    pairs = {frozenset({link.source_id, link.target_id}) for link in new_links}
    assert pairs == {
        frozenset({"internet:Moscow:wan", "internet:SPb:wan"}),
        frozenset({"internet:Moscow:wan", "internet:Kazan:wan"}),
    }


def test_rule_registered_in_registry() -> None:
    from zabbix_automap.topology.rules import RULES

    assert "internet.peer_links" in RULES
    assert RULES["internet.peer_links"].rule_cls is InternetPeerLinksRule
