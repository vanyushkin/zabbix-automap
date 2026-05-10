"""TopologyEngine — runs the topology rule pipeline and finalises the tree.

The engine is the single entry point that turns a list of ``EnrichedHost``
objects into a fully-populated :class:`TopologyTree`. It runs every registered
``TopologyRule`` in priority order (lowest first), wraps each rule's
``execute`` call in ``ctx.rule(name)`` so node/link provenance is recorded
automatically, isolates per-rule failures so one broken rule does not kill the
whole build, and finally invokes :func:`finalize_links` to populate
``lca_node_id`` on every link.

Each ``build()`` call returns a :class:`BuildReport` carrying both the
finalised tree and a list of :class:`RuleFailure` records for any rule that
raised an expected exception. Callers (e.g. ``Pipeline``) surface those
failures up the stack so swallowed errors stay visible.

Replaces the orchestration of the legacy ``builder.graph.build_tree`` function.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from pydantic import BaseModel

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    NodeType,
    TopologyTree,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.lca import finalize_links, prune_empty_containers
from zabbix_automap.topology.rules.base import TopologyRule

logger = logging.getLogger(__name__)


@dataclass
class RuleEntry:
    """A registered rule + its bound parameters and on/off switch.

    ``params`` is the validated pydantic model the rule's ``execute`` will
    receive. ``enabled=False`` skips execution while keeping the rule in the
    registry (useful for config-driven rule toggling without re-registering).
    """

    rule: TopologyRule
    params: BaseModel
    enabled: bool = True


@dataclass(frozen=True)
class RuleFailure:
    """One swallowed rule failure recorded by ``TopologyEngine.build``."""

    rule_name: str
    error_type: str
    message: str


@dataclass
class BuildReport:
    """Result of one ``TopologyEngine.build`` invocation.

    ``tree`` is the finalised tree (LCA filled, empty containers pruned).
    ``rule_failures`` carries one entry per rule whose ``execute`` raised an
    expected exception (``ValueError``/``KeyError``/``RuntimeError``).
    Programming bugs (``TypeError``, ``AssertionError``, etc.) still propagate.
    """

    tree: TopologyTree
    rule_failures: list[RuleFailure] = field(default_factory=list)


class TopologyEngine:
    """Pipeline orchestrator: runs registered rules and finalises the tree.

    Rules are sorted by ``priority`` once, at construction time, so subsequent
    mutations of the input list do not affect ``build()`` ordering.
    """

    def __init__(self, rules: list[RuleEntry]) -> None:
        self._rules: list[RuleEntry] = sorted(rules, key=lambda r: r.rule.priority)

    def build(self, hosts: list[EnrichedHost]) -> BuildReport:
        """Run the full pipeline against ``hosts`` and return a ``BuildReport``.

        Order of operations:
        1. Initialise an empty tree with a single root container.
        2. For each enabled rule whose ``applies_to`` returns True, call
           ``execute`` inside a ``ctx.rule(name)`` block. Per-rule failures
           (``ValueError`` / ``KeyError`` / ``RuntimeError``) are logged,
           recorded as :class:`RuleFailure` entries on the returned report,
           and swallowed so the remaining rules still run.
        3. After all rules complete, fill in ``lca_node_id`` on every link
           and prune empty containers.
        """
        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=hosts, tree=tree)
        failures: list[RuleFailure] = []

        for entry in self._rules:
            if not entry.enabled:
                continue
            if not entry.rule.applies_to(hosts):
                continue
            try:
                with ctx.rule(entry.rule.name):
                    entry.rule.execute(ctx, entry.params)
            except (ValueError, KeyError, RuntimeError) as exc:
                logger.error("rule %r failed: %s", entry.rule.name, exc, exc_info=True)
                failures.append(
                    RuleFailure(
                        rule_name=entry.rule.name,
                        error_type=type(exc).__name__,
                        message=str(exc),
                    )
                )
                continue
            logger.info(
                "topology rule applied: rule=%s priority=%d",
                entry.rule.name,
                entry.rule.priority,
            )

        finalize_links(tree)
        # Prune AFTER finalize_links: empty containers cannot be the LCA of any
        # link by construction (they have no descendants), so LCA computation
        # is unaffected by removing them afterwards.
        prune_empty_containers(tree)
        return BuildReport(tree=tree, rule_failures=failures)
