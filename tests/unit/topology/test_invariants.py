"""Topology invariants — Hypothesis properties over generated host lists.

Properties:
    - every non-root node carries at least one applied_rules entry,
    - every link has a non-empty lca_node_id.

These are the regression net that catches future rules forgetting to
register provenance or skipping ``finalize_links``.
"""

from __future__ import annotations

import string
from collections.abc import Iterator

from hypothesis import given, settings
from hypothesis import strategies as st

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    RawHostFacts,
    ResolvedField,
)
from zabbix_automap.topology.engine import RuleEntry, TopologyEngine
from zabbix_automap.topology.rules import RULES


def _string() -> st.SearchStrategy[str]:
    return st.text(
        alphabet=string.ascii_letters + string.digits + "-_",
        min_size=1,
        max_size=8,
    )


def _enriched_host() -> st.SearchStrategy[EnrichedHost]:
    return st.builds(
        lambda hid, name, city, role, networks, peers: EnrichedHost(
            raw=RawHostFacts(
                source="hyp",
                host_id=hid,
                technical_name=name,
                display_name=name,
            ),
            location=ResolvedField(value="EU", source="t", confidence=1.0),
            city=ResolvedField(value=city, source="t", confidence=1.0),
            role=ResolvedField(value=role, source="t", confidence=1.0),
            segment=None,
            clients=ResolvedField(value=frozenset(), source="default", confidence=0.0),
            networks=ResolvedField(value=list(networks), source="t", confidence=1.0),
            peers=ResolvedField(value=frozenset(peers), source="t", confidence=1.0),
        ),
        hid=_string(),
        name=_string(),
        city=st.sampled_from(["Moscow", "Berlin"]),
        role=st.sampled_from(["vm", "router", "hypervisor"]),
        networks=st.lists(
            st.sampled_from(["10.0.0.0/24", "10.0.1.0/24", "192.168.0.0/24"]),
            max_size=2,
        ),
        peers=st.lists(_string(), max_size=2),
    )


def host_lists() -> st.SearchStrategy[list[EnrichedHost]]:
    return st.lists(_enriched_host(), min_size=1, max_size=8)


def _walk(node: HierarchyNode) -> Iterator[HierarchyNode]:
    yield node
    for child in node.children:
        yield from _walk(child)


def _build_engine() -> TopologyEngine:
    entries: list[RuleEntry] = []
    for spec in RULES.values():
        entries.append(
            RuleEntry(
                rule=spec.rule_cls(),
                params=spec.params_cls(),
                enabled=True,
            )
        )
    return TopologyEngine(rules=entries)


@settings(max_examples=20, deadline=None)
@given(host_lists())
def test_no_node_with_empty_applied_rules(hosts: list[EnrichedHost]) -> None:
    engine = _build_engine()
    report = engine.build(hosts)
    nodes = list(_walk(report.tree.root))
    for node in nodes:
        if node.id == "root":
            continue
        assert node.metadata.applied_rules, (
            f"node {node.id} has no applied_rules — rule provenance lost"
        )


@settings(max_examples=20, deadline=None)
@given(host_lists())
def test_every_link_has_lca(hosts: list[EnrichedHost]) -> None:
    engine = _build_engine()
    report = engine.build(hosts)
    for link in report.tree.links:
        assert link.lca_node_id, f"link {link.source_id}->{link.target_id} has no lca_node_id"
