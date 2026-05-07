"""Tests for the declarative YAML DSL parser (Task 4.13)."""

from __future__ import annotations

import pytest
from pydantic import BaseModel, ValidationError

from tests.fixtures.enriched_hosts import build_enriched
from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    NodeType,
    TopologyTree,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.declarative import (
    DeclarativeRule,
    DeclarativeRuleSpec,
    parse_declarative_rules,
)
from zabbix_automap.topology.rules.base import TopologyRule
from zabbix_automap.topology.rules.initial_placement import (
    InitialPlacementParams,
    InitialPlacementRule,
)


class _NoParams(BaseModel):
    """Dummy params model for declarative rules (which ignore params)."""


def _setup_with_initial_placement(hosts: list[EnrichedHost]) -> TopologyContext:
    tree = TopologyTree(
        root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
    )
    ctx = TopologyContext(hosts=hosts, tree=tree)
    with ctx.rule("initial_placement"):
        InitialPlacementRule().execute(ctx, InitialPlacementParams())
    return ctx


# ---------------------------------------------------------------------------
# Spec validation
# ---------------------------------------------------------------------------


def test_declarative_rule_spec_validates_valid_yaml() -> None:
    """A complete YAML dict with name/priority/match/action parses cleanly."""
    spec = DeclarativeRuleSpec.model_validate(
        {
            "name": "ha_pair",
            "priority": 150,
            "match": {"role": "router"},
            "action": {
                "group_by": "tag.ha_pair_id",
                "create_container": {"label_template": "HA: ${group_value}"},
            },
        }
    )
    assert spec.name == "ha_pair"
    assert spec.priority == 150
    assert spec.match.role == "router"
    assert spec.action.group_by == "tag.ha_pair_id"
    assert spec.action.create_container.label_template == "HA: ${group_value}"


def test_declarative_rule_spec_rejects_missing_name() -> None:
    with pytest.raises(ValidationError):
        DeclarativeRuleSpec.model_validate(
            {
                "priority": 150,
                "match": {"role": "router"},
                "action": {
                    "group_by": "city",
                    "create_container": {"label_template": "X"},
                },
            }
        )


# ---------------------------------------------------------------------------
# applies_to
# ---------------------------------------------------------------------------


def test_applies_to_role_match() -> None:
    rule = DeclarativeRule(
        DeclarativeRuleSpec.model_validate(
            {
                "name": "r",
                "priority": 100,
                "match": {"role": "router"},
                "action": {
                    "group_by": "city",
                    "create_container": {"label_template": "${city}"},
                },
            }
        )
    )
    assert rule.applies_to([build_enriched(role="router")]) is True
    assert rule.applies_to([build_enriched(role="server")]) is False


def test_applies_to_tag_match() -> None:
    rule = DeclarativeRule(
        DeclarativeRuleSpec.model_validate(
            {
                "name": "r",
                "priority": 100,
                "match": {"tag": {"ha_pair": "true"}},
                "action": {
                    "group_by": "city",
                    "create_container": {"label_template": "${city}"},
                },
            }
        )
    )
    assert rule.applies_to([build_enriched(tags={"ha_pair": ["true"]})]) is True
    assert rule.applies_to([build_enriched(tags={"ha_pair": ["false"]})]) is False
    assert rule.applies_to([build_enriched()]) is False


def test_applies_to_combined_role_and_tag_must_both_match() -> None:
    rule = DeclarativeRule(
        DeclarativeRuleSpec.model_validate(
            {
                "name": "r",
                "priority": 100,
                "match": {"role": "router", "tag": {"ha_pair": "true"}},
                "action": {
                    "group_by": "city",
                    "create_container": {"label_template": "${city}"},
                },
            }
        )
    )
    matching = build_enriched(role="router", tags={"ha_pair": ["true"]})
    role_only = build_enriched(role="router")
    tag_only = build_enriched(role="server", tags={"ha_pair": ["true"]})
    assert rule.applies_to([matching]) is True
    assert rule.applies_to([role_only]) is False
    assert rule.applies_to([tag_only]) is False


# ---------------------------------------------------------------------------
# execute — grouping & template substitution
# ---------------------------------------------------------------------------


def test_execute_groups_hosts_under_new_container() -> None:
    """Two hosts share role=server in city=Moscow → both reparented under
    a new container labelled with the group_by value (the city)."""
    a = build_enriched(host_id="1", city="Moscow", role="server")
    b = build_enriched(host_id="2", city="Moscow", role="server")
    ctx = _setup_with_initial_placement([a, b])

    rule = DeclarativeRule(
        DeclarativeRuleSpec.model_validate(
            {
                "name": "city_grouper",
                "priority": 100,
                "match": {"role": "server"},
                "action": {
                    "group_by": "city",
                    "create_container": {"label_template": "City: ${group_value}"},
                },
            }
        )
    )
    with ctx.rule(rule.name):
        rule.execute(ctx, _NoParams())

    new = ctx.find_nodes(
        node_type=NodeType.CONTAINER,
        predicate=lambda n: n.label == "City: Moscow",
    )
    assert len(new) == 1
    container = new[0]
    host_ids = {c.id for c in container.children}
    assert host_ids == {"host:1", "host:2"}


def test_group_by_tag_resolves_first_tag_value() -> None:
    a = build_enriched(host_id="1", role="router", tags={"ha_id": ["pair-a"]})
    b = build_enriched(host_id="2", role="router", tags={"ha_id": ["pair-b"]})
    ctx = _setup_with_initial_placement([a, b])

    rule = DeclarativeRule(
        DeclarativeRuleSpec.model_validate(
            {
                "name": "ha",
                "priority": 100,
                "match": {"role": "router"},
                "action": {
                    "group_by": "tag.ha_id",
                    "create_container": {"label_template": "HA: ${group_value}"},
                },
            }
        )
    )
    with ctx.rule(rule.name):
        rule.execute(ctx, _NoParams())

    pair_a = ctx.find_nodes(
        node_type=NodeType.CONTAINER, predicate=lambda n: n.label == "HA: pair-a"
    )
    pair_b = ctx.find_nodes(
        node_type=NodeType.CONTAINER, predicate=lambda n: n.label == "HA: pair-b"
    )
    assert len(pair_a) == 1
    assert len(pair_b) == 1
    assert [c.id for c in pair_a[0].children] == ["host:1"]
    assert [c.id for c in pair_b[0].children] == ["host:2"]


def test_group_by_extras_resolves_extras_value() -> None:
    a = build_enriched(host_id="1", role="server", extras={"cluster": "prod"})
    b = build_enriched(host_id="2", role="server", extras={"cluster": "prod"})
    c = build_enriched(host_id="3", role="server", extras={"cluster": "stage"})
    ctx = _setup_with_initial_placement([a, b, c])

    rule = DeclarativeRule(
        DeclarativeRuleSpec.model_validate(
            {
                "name": "k8s",
                "priority": 100,
                "match": {"role": "server"},
                "action": {
                    "group_by": "extras.cluster",
                    "create_container": {"label_template": "K8s: ${group_value}"},
                },
            }
        )
    )
    with ctx.rule(rule.name):
        rule.execute(ctx, _NoParams())

    prod = ctx.find_nodes(node_type=NodeType.CONTAINER, predicate=lambda n: n.label == "K8s: prod")
    stage = ctx.find_nodes(
        node_type=NodeType.CONTAINER, predicate=lambda n: n.label == "K8s: stage"
    )
    assert len(prod) == 1
    assert len(stage) == 1
    assert {c.id for c in prod[0].children} == {"host:1", "host:2"}
    assert {c.id for c in stage[0].children} == {"host:3"}


def test_label_template_group_value_substitution() -> None:
    host = build_enriched(host_id="1", city="Moscow", role="server")
    ctx = _setup_with_initial_placement([host])

    rule = DeclarativeRule(
        DeclarativeRuleSpec.model_validate(
            {
                "name": "r",
                "priority": 100,
                "match": {"role": "server"},
                "action": {
                    "group_by": "city",
                    "create_container": {"label_template": "K8s: ${group_value}"},
                },
            }
        )
    )
    with ctx.rule(rule.name):
        rule.execute(ctx, _NoParams())

    found = ctx.find_nodes(
        node_type=NodeType.CONTAINER, predicate=lambda n: n.label == "K8s: Moscow"
    )
    assert len(found) == 1


def test_label_template_can_use_semantic_field_names() -> None:
    host = build_enriched(host_id="1", city="Moscow", role="server")
    ctx = _setup_with_initial_placement([host])

    rule = DeclarativeRule(
        DeclarativeRuleSpec.model_validate(
            {
                "name": "r",
                "priority": 100,
                "match": {"role": "server"},
                "action": {
                    "group_by": "city",
                    "create_container": {"label_template": "${city}-${role}"},
                },
            }
        )
    )
    with ctx.rule(rule.name):
        rule.execute(ctx, _NoParams())

    found = ctx.find_nodes(
        node_type=NodeType.CONTAINER, predicate=lambda n: n.label == "Moscow-server"
    )
    assert len(found) == 1


def test_hosts_without_group_by_value_are_skipped() -> None:
    """If a host matches but the group_by selector resolves to None, the
    host is left in place — no container is created and no move occurs."""
    a = build_enriched(host_id="1", role="router", tags={"ha_id": ["pair-a"]})
    b = build_enriched(host_id="2", role="router")  # no ha_id tag
    ctx = _setup_with_initial_placement([a, b])

    parent_b_before = ctx.parent_of("host:2")
    assert parent_b_before is not None

    rule = DeclarativeRule(
        DeclarativeRuleSpec.model_validate(
            {
                "name": "ha",
                "priority": 100,
                "match": {"role": "router"},
                "action": {
                    "group_by": "tag.ha_id",
                    "create_container": {"label_template": "HA: ${group_value}"},
                },
            }
        )
    )
    with ctx.rule(rule.name):
        rule.execute(ctx, _NoParams())

    pair_a = ctx.find_nodes(
        node_type=NodeType.CONTAINER, predicate=lambda n: n.label == "HA: pair-a"
    )
    assert len(pair_a) == 1
    assert [c.id for c in pair_a[0].children] == ["host:1"]
    # host:2 was not moved
    assert ctx.parent_of("host:2") is parent_b_before


def test_multiple_hosts_with_same_group_value_share_container() -> None:
    """Three hosts with role=server in same city → one new container with
    all three children."""
    hosts = [
        build_enriched(host_id="1", city="Moscow", role="server"),
        build_enriched(host_id="2", city="Moscow", role="server"),
        build_enriched(host_id="3", city="Moscow", role="server"),
    ]
    ctx = _setup_with_initial_placement(hosts)

    rule = DeclarativeRule(
        DeclarativeRuleSpec.model_validate(
            {
                "name": "city",
                "priority": 100,
                "match": {"role": "server"},
                "action": {
                    "group_by": "city",
                    "create_container": {"label_template": "City: ${group_value}"},
                },
            }
        )
    )
    with ctx.rule(rule.name):
        rule.execute(ctx, _NoParams())

    found = ctx.find_nodes(
        node_type=NodeType.CONTAINER, predicate=lambda n: n.label == "City: Moscow"
    )
    assert len(found) == 1
    assert {c.id for c in found[0].children} == {"host:1", "host:2", "host:3"}


# ---------------------------------------------------------------------------
# parse_declarative_rules + Protocol compliance
# ---------------------------------------------------------------------------


def test_parse_declarative_rules_builds_instances() -> None:
    specs = [
        {
            "name": "alpha",
            "priority": 50,
            "match": {"role": "router"},
            "action": {
                "group_by": "city",
                "create_container": {"label_template": "X"},
            },
        },
        {
            "name": "beta",
            "priority": 75,
            "match": {"tag": {"k": "v"}},
            "action": {
                "group_by": "city",
                "create_container": {"label_template": "Y"},
            },
        },
    ]
    rules = parse_declarative_rules(specs)
    assert [r.name for r in rules] == ["alpha", "beta"]
    assert all(isinstance(r, DeclarativeRule) for r in rules)


def test_declarative_rule_satisfies_topology_rule_protocol() -> None:
    rule = DeclarativeRule(
        DeclarativeRuleSpec.model_validate(
            {
                "name": "r",
                "priority": 100,
                "match": {"role": "router"},
                "action": {
                    "group_by": "city",
                    "create_container": {"label_template": "X"},
                },
            }
        )
    )
    assert isinstance(rule, TopologyRule)


def test_description_defaults_to_rule_name_phrase() -> None:
    rule = DeclarativeRule(
        DeclarativeRuleSpec.model_validate(
            {
                "name": "ha_pair",
                "priority": 100,
                "match": {"role": "router"},
                "action": {
                    "group_by": "city",
                    "create_container": {"label_template": "X"},
                },
            }
        )
    )
    assert "ha_pair" in rule.description

    rule2 = DeclarativeRule(
        DeclarativeRuleSpec.model_validate(
            {
                "name": "ha_pair",
                "priority": 100,
                "description": "Custom description",
                "match": {"role": "router"},
                "action": {
                    "group_by": "city",
                    "create_container": {"label_template": "X"},
                },
            }
        )
    )
    assert rule2.description == "Custom description"
