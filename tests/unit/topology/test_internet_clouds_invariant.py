"""Regression test for the at-most-2-internet-clouds invariant."""

from __future__ import annotations

from collections.abc import Iterator

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    NodeType,
    RawHostFacts,
    ResolvedField,
)
from zabbix_automap.topology.engine import RuleEntry, TopologyEngine
from zabbix_automap.topology.rules import RULES


def _host(
    *,
    host_id: str,
    city: str,
    role: str,
    networks: list[str] | None = None,
) -> EnrichedHost:
    nets = networks or []
    return EnrichedHost(
        raw=RawHostFacts(
            source="test",
            host_id=host_id,
            technical_name=host_id,
            display_name=host_id,
        ),
        location=ResolvedField(value="EU", source="t", confidence=1.0),
        city=ResolvedField(value=city, source="t", confidence=1.0),
        role=ResolvedField(value=role, source="t", confidence=1.0),
        segment=None,
        clients=ResolvedField(value=frozenset(), source="default", confidence=0.0),
        networks=ResolvedField(value=nets, source="t", confidence=1.0),
        peers=ResolvedField(value=frozenset(), source="t", confidence=1.0),
    )


def _build_engine() -> TopologyEngine:
    entries: list[RuleEntry] = []
    for spec in RULES.values():
        entries.append(
            RuleEntry(rule=spec.rule_cls(), params=spec.params_cls(), enabled=True),
        )
    return TopologyEngine(rules=entries)


def _walk(node: HierarchyNode) -> Iterator[HierarchyNode]:
    yield node
    for c in node.children:
        yield from _walk(c)


def test_moscow_with_overlapping_network_does_not_get_third_internet_cloud() -> None:
    """A network-prefix overlap between Moscow's vm and Berlin's router was
    causing a third INTERNET cloud in Moscow. Spec invariant: <=2 clouds
    per city (:wan + :edge)."""
    hosts = [
        _host(host_id="m_vm1", city="Moscow", role="vm"),
        _host(host_id="m_router", city="Moscow", role="router"),
        _host(host_id="m_hyp", city="Moscow", role="hypervisor"),
        _host(
            host_id="m_vm2",
            city="Moscow",
            role="vm",
            networks=["10.0.1.0/24"],
        ),
        _host(
            host_id="b_router",
            city="Berlin",
            role="router",
            networks=["10.0.1.0/24"],
        ),
    ]

    engine = _build_engine()
    report = engine.build(hosts)

    moscow = next(
        n for n in _walk(report.tree.root) if n.metadata.kind == "city" and "Moscow" in n.id
    )
    internet_children = [c for c in moscow.children if c.node_type == NodeType.INTERNET]
    assert len(internet_children) <= 2, (
        f"Moscow has {len(internet_children)} internet clouds: {[c.id for c in internet_children]}"
    )
