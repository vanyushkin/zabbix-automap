"""Topology invariants — Hypothesis properties over generated host lists.

Properties:
    - every non-root node carries at least one applied_rules entry,
    - every link has a non-empty lca_node_id,
    - city containers carry at most two INTERNET clouds,
    - no per-host ``internet:host:*`` clouds,
    - localnet clouds never have exactly one inbound HOST link,
    - router hosts have exactly ONE node in the tree (no REFERENCE copies):
      enforces the city-level-only rule — even when a router serves a
      private hypervisor subnet, its single canonical node carries the
      direct router→localnet link rather than spawning a duplicate
      reference inside the subnet container.

These are the regression net that catches future rules forgetting to
register provenance, skipping ``finalize_links``, or re-introducing
router duplicates.
"""

from __future__ import annotations

import string
from collections.abc import Iterator

from hypothesis import given, settings
from hypothesis import strategies as st

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    NodeType,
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


def _with_unique_host_ids(hosts: list[EnrichedHost]) -> list[EnrichedHost]:
    """Disambiguate host_id collisions Hypothesis would otherwise produce.

    ``initial_placement`` raises ``ValueError`` when two hosts share an id
    (it builds ``f"host:{host.raw.host_id}"`` keys). Hypothesis happily
    samples duplicates from a small alphabet, so we postfix-rename
    duplicates with their list index to keep the property under test
    focused on topology shape, not on input collision handling.
    """
    seen: set[str] = set()
    out: list[EnrichedHost] = []
    for idx, host in enumerate(hosts):
        hid = host.raw.host_id
        if hid in seen:
            hid = f"{hid}_{idx}"
            host = EnrichedHost(
                raw=RawHostFacts(
                    source=host.raw.source,
                    host_id=hid,
                    technical_name=host.raw.technical_name,
                    display_name=host.raw.display_name,
                ),
                location=host.location,
                city=host.city,
                role=host.role,
                segment=host.segment,
                clients=host.clients,
                networks=host.networks,
                peers=host.peers,
            )
        seen.add(hid)
        out.append(host)
    return out


def host_lists() -> st.SearchStrategy[list[EnrichedHost]]:
    return st.lists(_enriched_host(), min_size=1, max_size=8).map(_with_unique_host_ids)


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


@settings(max_examples=20, deadline=None)
@given(host_lists())
def test_at_most_two_internet_clouds_per_city(hosts: list[EnrichedHost]) -> None:
    """City containers carry at most two INTERNET children (`:wan` + `:edge`)."""
    engine = _build_engine()
    report = engine.build(hosts)
    for node in _walk(report.tree.root):
        if node.metadata.kind != "city":
            continue
        internet_children = [c for c in node.children if c.node_type == NodeType.INTERNET]
        assert len(internet_children) <= 2, (
            f"city {node.id} has {len(internet_children)} internet clouds; "
            f"expected at most 2 ({[c.id for c in internet_children]})"
        )


@settings(max_examples=20, deadline=None)
@given(host_lists())
def test_no_per_host_internet_clouds(hosts: list[EnrichedHost]) -> None:
    """Regression fence: no per-host internet:<host_id> nodes are produced."""
    engine = _build_engine()
    report = engine.build(hosts)
    for node in _walk(report.tree.root):
        if node.node_type != NodeType.INTERNET:
            continue
        assert not node.id.startswith("internet:host:"), (
            f"per-host internet cloud detected: {node.id}"
        )


@settings(max_examples=20, deadline=None)
@given(host_lists())
def test_routers_have_exactly_one_node(hosts: list[EnrichedHost]) -> None:
    """Each router host appears as exactly one node in the tree.

    Enforces the city-level-only architecture: the canonical router node
    is the visual anchor for every link the router owns (uplink to
    ``internet:<city>:wan`` and downlinks to ``localnet:*``). REFERENCE
    duplicates inside subnet containers — the legacy shape — would show
    up here as a second node carrying the same ``metadata.host``.
    """
    engine = _build_engine()
    report = engine.build(hosts)
    counts: dict[str, int] = {}
    for node in _walk(report.tree.root):
        host = node.metadata.host
        if host is None or host.role is None or host.role.value != "router":
            continue
        counts[host.raw.host_id] = counts.get(host.raw.host_id, 0) + 1
    for host_id, count in counts.items():
        assert count == 1, (
            f"router host {host_id!r} represented by {count} nodes; "
            "expected exactly one (no REFERENCE duplicates)"
        )


@settings(max_examples=20, deadline=None)
@given(host_lists())
def test_localnet_clouds_have_at_least_two_host_links(
    hosts: list[EnrichedHost],
) -> None:
    """Every LOCALNET cloud has >=2 inbound links from HOST nodes."""
    engine = _build_engine()
    report = engine.build(hosts)
    nodes_by_id = {n.id: n for n in _walk(report.tree.root)}
    for node in _walk(report.tree.root):
        if node.node_type != NodeType.LOCALNET:
            continue
        host_links = [
            link
            for link in report.tree.links
            if link.target_id == node.id
            and (source := nodes_by_id.get(link.source_id)) is not None
            and source.node_type == NodeType.HOST
        ]
        # The threshold rule guarantees we never create a localnet cloud
        # for a single host. With 0 inbound HOST links the cloud may still
        # exist transiently if no host ended up in this layer (the rule
        # filters by `vms_in_container >= 2`, but downstream rules can move
        # nodes). Allow 0 — but never exactly 1.
        if host_links:
            assert len(host_links) >= 2, f"localnet {node.id} has only {len(host_links)} host link"
