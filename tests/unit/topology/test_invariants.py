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


# --- Waypoint invariants -------------------------------------------------

from zabbix_automap.contracts import (  # noqa: E402 — append-style imports per existing file convention
    Geometry,
    ItemRef,
    LabelPlacement,
    LaneGrid,
    LaneSegment,
    LayoutResult,
    NodeMetadata,
    TopologyLink,
    TopologyTree,
)
from zabbix_automap.routing.lane_track import LaneTrackStrategy  # noqa: E402


def _make_routed_layout() -> LayoutResult:
    """Run LaneTrackStrategy on a 2-host layout with a labeled link."""
    h1 = HierarchyNode(
        id="host:1",
        label="a",
        node_type=NodeType.HOST,
        geometry=Geometry(x=10, y=10, width=24, height=24),
    )
    h2 = HierarchyNode(
        id="host:2",
        label="b",
        node_type=NodeType.HOST,
        geometry=Geometry(x=200, y=200, width=24, height=24),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[h1, h2],
        geometry=Geometry(x=0, y=0, width=300, height=300),
        metadata=NodeMetadata(
            lane_grid=LaneGrid(
                rows=(LaneSegment(axis="horizontal", x=0, y=110, length=300, container_id="root"),),
                cols=(LaneSegment(axis="vertical", x=110, y=0, length=300, container_id="root"),),
                outer=(),
            ),
        ),
    )
    in_ref = ItemRef(item_id="i1", technical_host="h", key="net.if.in[eth0]")
    out_ref = ItemRef(item_id="i2", technical_host="h", key="net.if.out[eth0]")
    tree = TopologyTree(
        root=root,
        links=[
            TopologyLink(
                source_id="host:1",
                target_id="host:2",
                lca_node_id="root",
                in_metric=in_ref,
                out_metric=out_ref,
                label_placement=LabelPlacement.LINK_LINE,
                label_override="10.0.0.1",
                applied_rules=["test"],
            )
        ],
    )
    layout = LayoutResult(
        tree=tree,
        canvas=Geometry(x=0, y=0, width=300, height=300),
        icon_size=24,
        scale=1.0,
    )
    LaneTrackStrategy().route(layout)
    return layout


def _walk_nodes(node: HierarchyNode) -> Iterator[HierarchyNode]:
    yield node
    for c in node.children:
        yield from _walk_nodes(c)


def test_invariant_waypoint_kind_and_no_host() -> None:
    """Every WAYPOINT has metadata.kind=='waypoint' and metadata.host is None."""
    layout = _make_routed_layout()
    for node in _walk_nodes(layout.tree.root):
        if node.node_type == NodeType.WAYPOINT:
            assert node.metadata.kind == "waypoint"
            assert node.metadata.host is None


def test_invariant_each_labeled_link_has_one_label_host_waypoint() -> None:
    """Exactly one waypoint per labeled link carries hosts_label='true'."""
    layout = _make_routed_layout()
    label_hosts = [
        n
        for n in _walk_nodes(layout.tree.root)
        if n.node_type == NodeType.WAYPOINT and n.metadata.extra.get("hosts_label") == "true"
    ]
    assert len(label_hosts) == 1


def test_invariant_waypoint_geometry_inside_canvas() -> None:
    """Every waypoint's geometry sits inside layout.canvas."""
    layout = _make_routed_layout()
    cx0, cy0 = layout.canvas.x, layout.canvas.y
    cx1, cy1 = cx0 + layout.canvas.width, cy0 + layout.canvas.height
    for node in _walk_nodes(layout.tree.root):
        if node.node_type != NodeType.WAYPOINT or node.geometry is None:
            continue
        g = node.geometry
        assert cx0 <= g.x and g.x + g.width <= cx1
        assert cy0 <= g.y and g.y + g.height <= cy1


def test_invariant_waypoint_does_not_overlap_leaf_icons() -> None:
    """Waypoints don't overlap host/router/cloud geometries (>= 4 px gap)."""
    layout = _make_routed_layout()
    leaves = [
        n
        for n in _walk_nodes(layout.tree.root)
        if n.node_type in (NodeType.HOST, NodeType.GATEWAY, NodeType.INTERNET, NodeType.LOCALNET)
        and n.geometry is not None
    ]
    for wp in (n for n in _walk_nodes(layout.tree.root) if n.node_type == NodeType.WAYPOINT):
        assert wp.geometry is not None
        wg = wp.geometry
        for leaf in leaves:
            assert leaf.geometry is not None
            lg = leaf.geometry
            assert (
                wg.x + wg.width + 4 <= lg.x
                or lg.x + lg.width + 4 <= wg.x
                or wg.y + wg.height + 4 <= lg.y
                or lg.y + lg.height + 4 <= wg.y
            ), f"waypoint {wp.id} overlaps leaf {leaf.id}"


def test_invariant_waypoint_applied_rules_contains_edge_router() -> None:
    """Every waypoint records 'edge_router' in metadata.applied_rules."""
    layout = _make_routed_layout()
    for node in _walk_nodes(layout.tree.root):
        if node.node_type == NodeType.WAYPOINT:
            assert "edge_router" in node.metadata.applied_rules
