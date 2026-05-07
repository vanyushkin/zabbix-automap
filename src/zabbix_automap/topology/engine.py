"""TopologyEngine — runs the topology rule pipeline and finalises the tree.

The engine is the single entry point that turns a list of ``EnrichedHost``
objects into a fully-populated :class:`TopologyTree`. It runs every registered
``TopologyRule`` in priority order (lowest first), wraps each rule's
``execute`` call in ``ctx.rule(name)`` so node/link provenance is recorded
automatically, isolates per-rule failures so one broken rule does not kill the
whole build, and finally invokes :func:`finalize_links` to populate
``lca_node_id`` on every link.

Replaces the orchestration of the legacy ``builder.graph.build_tree`` function.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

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


class TopologyEngine:
    """Pipeline orchestrator: runs registered rules and finalises the tree.

    Rules are sorted by ``priority`` once, at construction time, so subsequent
    mutations of the input list do not affect ``build()`` ordering.
    """

    def __init__(self, rules: list[RuleEntry]) -> None:
        self._rules: list[RuleEntry] = sorted(rules, key=lambda r: r.rule.priority)

    def build(self, hosts: list[EnrichedHost]) -> TopologyTree:
        """Run the full pipeline against ``hosts`` and return the resulting tree.

        Order of operations:
        1. Initialise an empty tree with a single root container.
        2. For each enabled rule whose ``applies_to`` returns True, call
           ``execute`` inside a ``ctx.rule(name)`` block. Per-rule failures
           (``ValueError`` / ``KeyError`` / ``RuntimeError``) are logged and
           swallowed so the remaining rules still run.
        3. After all rules complete, fill in ``lca_node_id`` on every link.
        """
        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=hosts, tree=tree)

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

        finalize_links(tree)
        # Prune AFTER finalize_links: empty containers cannot be the LCA of any
        # link by construction (they have no descendants), so LCA computation
        # is unaffected by removing them afterwards.
        prune_empty_containers(tree)
        return tree
