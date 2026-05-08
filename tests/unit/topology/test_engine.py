"""Unit tests for TopologyEngine (Task 4.12)."""

from __future__ import annotations

import logging

import pytest
from pydantic import BaseModel

from tests.fixtures.enriched_hosts import build_enriched
from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    NodeType,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.engine import RuleEntry, TopologyEngine
from zabbix_automap.topology.rules.initial_placement import (
    InitialPlacementParams,
    InitialPlacementRule,
)


class _NoParams(BaseModel):
    pass


class _StubRule:
    """Stub rule that records its name in a shared list when executed."""

    def __init__(self, name: str, priority: int, recorder: list[str]) -> None:
        self.name = name
        self.priority = priority
        self.description = "stub"
        self._recorder = recorder

    def applies_to(self, _hosts: list[EnrichedHost]) -> bool:
        return True

    def execute(self, _ctx: TopologyContext, _params: BaseModel) -> None:
        self._recorder.append(self.name)


class _SkipRule:
    """Stub rule whose applies_to always returns False."""

    name: str = "skip"
    priority: int = 100
    description: str = "always skipped"

    def __init__(self, recorder: list[str]) -> None:
        self._recorder = recorder

    def applies_to(self, _hosts: list[EnrichedHost]) -> bool:
        return False

    def execute(self, _ctx: TopologyContext, _params: BaseModel) -> None:
        self._recorder.append(self.name)


class _BombRule:
    """Stub rule that always raises ValueError when executed."""

    name: str = "bomb"
    priority: int = 50
    description: str = "always fails"

    def applies_to(self, _hosts: list[EnrichedHost]) -> bool:
        return True

    def execute(self, _ctx: TopologyContext, _params: BaseModel) -> None:
        raise ValueError("intentional test failure")


def test_empty_rules_returns_root_only_tree() -> None:
    """No rules registered → tree has only the root container, no links."""
    engine = TopologyEngine([])
    tree = engine.build([build_enriched(host_id="1")]).tree
    assert tree.root.id == "root"
    assert tree.root.label == "Network"
    assert tree.root.node_type == NodeType.CONTAINER
    assert tree.root.children == []
    assert tree.links == []


def test_empty_hosts_returns_root_only_tree() -> None:
    """Engine.build([]) with rules registered: rules' applies_to returns False
    for empty host lists, so the tree is just root with no children/links."""
    engine = TopologyEngine(
        [RuleEntry(rule=InitialPlacementRule(), params=InitialPlacementParams())]
    )
    tree = engine.build([]).tree
    assert tree.root.id == "root"
    assert tree.root.children == []
    assert tree.links == []


def _find(root: HierarchyNode, target_id: str) -> HierarchyNode | None:
    if root.id == target_id:
        return root
    for child in root.children:
        hit = _find(child, target_id)
        if hit is not None:
            return hit
    return None


def test_single_rule_executes() -> None:
    """One rule passed → it runs and places the host."""
    host = build_enriched(host_id="42", location="Russia", city="Moscow", role="server")
    engine = TopologyEngine(
        [RuleEntry(rule=InitialPlacementRule(), params=InitialPlacementParams())]
    )
    tree = engine.build([host]).tree
    assert tree.root.children, "expected initial_placement to populate tree"
    assert _find(tree.root, "host:42") is not None


def test_rules_execute_in_priority_order() -> None:
    """Rules run lowest-priority-first regardless of input order."""
    recorder: list[str] = []
    engine = TopologyEngine(
        [
            RuleEntry(
                rule=_StubRule("late", priority=200, recorder=recorder),
                params=_NoParams(),
            ),
            RuleEntry(
                rule=_StubRule("early", priority=100, recorder=recorder),
                params=_NoParams(),
            ),
            RuleEntry(
                rule=_StubRule("middle", priority=150, recorder=recorder),
                params=_NoParams(),
            ),
        ]
    )
    engine.build([build_enriched(host_id="1")])
    assert recorder == ["early", "middle", "late"]


def test_disabled_rule_skipped() -> None:
    """RuleEntry(enabled=False) → rule is not executed."""
    recorder: list[str] = []
    engine = TopologyEngine(
        [
            RuleEntry(
                rule=_StubRule("on", priority=50, recorder=recorder),
                params=_NoParams(),
            ),
            RuleEntry(
                rule=_StubRule("off", priority=100, recorder=recorder),
                params=_NoParams(),
                enabled=False,
            ),
        ]
    )
    engine.build([build_enriched(host_id="1")])
    assert recorder == ["on"]


def test_rule_with_applies_to_false_skipped() -> None:
    """A rule whose applies_to returns False is not executed."""
    recorder: list[str] = []
    engine = TopologyEngine(
        [
            RuleEntry(rule=_SkipRule(recorder), params=_NoParams()),
            RuleEntry(
                rule=_StubRule("after", priority=200, recorder=recorder),
                params=_NoParams(),
            ),
        ]
    )
    engine.build([build_enriched(host_id="1")])
    assert recorder == ["after"]


def test_failed_rule_does_not_kill_pipeline(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A rule that raises ValueError is logged and the pipeline continues."""
    recorder: list[str] = []
    engine = TopologyEngine(
        [
            RuleEntry(rule=_BombRule(), params=_NoParams()),
            RuleEntry(
                rule=_StubRule("after_bomb", priority=100, recorder=recorder),
                params=_NoParams(),
            ),
        ]
    )
    with caplog.at_level(logging.ERROR, logger="zabbix_automap.topology.engine"):
        engine.build([build_enriched(host_id="1")])
    assert recorder == ["after_bomb"]
    assert any("bomb" in rec.message for rec in caplog.records)
    assert any("intentional test failure" in rec.message for rec in caplog.records)


def test_provenance_recorded_on_node() -> None:
    """A node touched by a rule should have that rule name in metadata.applied_rules."""
    host = build_enriched(host_id="1", location="Russia", city="Moscow", role="server")
    engine = TopologyEngine(
        [RuleEntry(rule=InitialPlacementRule(), params=InitialPlacementParams())]
    )
    tree = engine.build([host]).tree

    host_node = _find(tree.root, "host:1")
    assert host_node is not None
    assert "initial_placement" in host_node.metadata.applied_rules


def test_finalize_links_populates_lca() -> None:
    """After build, every link has a non-empty lca_node_id."""
    host_a = build_enriched(
        host_id="1",
        role="router",
        location="Russia",
        city="Moscow",
        networks=["10.0.0.0/24"],
    )
    host_b = build_enriched(
        host_id="2",
        role="vm",
        location="Russia",
        city="Moscow",
        networks=["10.0.0.0/24"],
    )
    from zabbix_automap.topology.rules import RULES

    entries = [RuleEntry(rule=spec.rule_cls(), params=spec.params_cls()) for spec in RULES.values()]
    engine = TopologyEngine(entries)
    tree = engine.build([host_a, host_b]).tree

    assert tree.links, "expected at least one link for this dataset"
    for link in tree.links:
        assert link.lca_node_id != "", f"link {link.source_id}->{link.target_id} missing LCA"


def test_rules_sorted_at_init_not_at_build() -> None:
    """Engine sorts rules at __init__; mutating the input list afterwards
    must not change build order."""
    recorder: list[str] = []
    rules_input = [
        RuleEntry(
            rule=_StubRule("late", priority=200, recorder=recorder),
            params=_NoParams(),
        ),
        RuleEntry(
            rule=_StubRule("early", priority=100, recorder=recorder),
            params=_NoParams(),
        ),
    ]
    engine = TopologyEngine(rules_input)
    rules_input.clear()  # mutate input post-construction
    engine.build([build_enriched(host_id="1")])
    assert recorder == ["early", "late"]


class TestBuildReport:
    def test_build_returns_buildreport_with_tree_and_no_failures(self) -> None:
        from zabbix_automap.topology.engine import BuildReport, RuleFailure

        engine = TopologyEngine(rules=[])
        report = engine.build([])
        assert isinstance(report, BuildReport)
        assert report.tree.root.id == "root"
        assert report.rule_failures == []
        assert all(isinstance(f, RuleFailure) for f in report.rule_failures)

    def test_rule_failure_recorded_when_rule_raises(self) -> None:
        from zabbix_automap.topology.engine import (
            BuildReport,
            RuleFailure,
        )

        class _BoomParams(BaseModel):
            pass

        class _BoomRule:
            name = "boom"
            priority = 50
            description = "always raises"

            def applies_to(self, hosts: list[EnrichedHost]) -> bool:
                del hosts
                return True

            def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
                raise ValueError("boom kaboom")

        engine = TopologyEngine(rules=[RuleEntry(rule=_BoomRule(), params=_BoomParams())])
        report: BuildReport = engine.build([])
        assert len(report.rule_failures) == 1
        failure: RuleFailure = report.rule_failures[0]
        assert failure.rule_name == "boom"
        assert failure.error_type == "ValueError"
        assert "boom kaboom" in failure.message
