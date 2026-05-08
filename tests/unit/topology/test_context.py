"""Unit tests for TopologyContext (Task 4.1)."""

from __future__ import annotations

import pytest

from tests.fixtures.enriched_hosts import build_enriched
from zabbix_automap.contracts import (
    HierarchyNode,
    ItemRef,
    LabelPlacement,
    NodeMetadata,
    NodeType,
    TopologyTree,
)
from zabbix_automap.topology.context import TopologyContext


def _make_tree() -> TopologyTree:
    root = HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
    return TopologyTree(root=root)


class TestRuleContextManager:
    def test_active_rule_set_during_block(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        node = HierarchyNode(id="h1", label="h1", node_type=NodeType.HOST)
        with ctx.rule("rule-A"):
            ctx.add_node(node, parent_id="root")
        assert node.metadata.applied_rules == ["rule-A"]

    def test_active_rule_restored_after_exit(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        with ctx.rule("outer"):
            with ctx.rule("inner"):
                inner_node = HierarchyNode(id="inner", label="i", node_type=NodeType.HOST)
                ctx.add_node(inner_node, parent_id="root")
            # After exiting inner, outer should be active again
            outer_node = HierarchyNode(id="outer", label="o", node_type=NodeType.HOST)
            ctx.add_node(outer_node, parent_id="root")
        assert inner_node.metadata.applied_rules == ["inner"]
        assert outer_node.metadata.applied_rules == ["outer"]

    def test_no_active_rule_means_no_provenance_recorded(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        node = HierarchyNode(id="x", label="x", node_type=NodeType.HOST)
        ctx.add_node(node, parent_id="root")
        assert node.metadata.applied_rules == []


class TestFindHosts:
    def test_filter_by_role(self) -> None:
        router = build_enriched(host_id="1", technical_name="r1", role="router")
        server = build_enriched(host_id="2", technical_name="s1", role="server")
        ctx = TopologyContext(hosts=[router, server], tree=_make_tree())
        result = ctx.find_hosts(role="router")
        assert result == [router]

    def test_filter_by_tag(self) -> None:
        a = build_enriched(host_id="1", technical_name="a", tags={"client": ["acme", "globex"]})
        b = build_enriched(host_id="2", technical_name="b", tags={"client": ["other"]})
        c = build_enriched(host_id="3", technical_name="c", tags={})
        ctx = TopologyContext(hosts=[a, b, c], tree=_make_tree())
        result = ctx.find_hosts(tag=("client", "acme"))
        assert result == [a]

    def test_filter_by_predicate(self) -> None:
        a = build_enriched(host_id="1", technical_name="aaa", role="server")
        b = build_enriched(host_id="2", technical_name="bbb", role="server")
        ctx = TopologyContext(hosts=[a, b], tree=_make_tree())
        result = ctx.find_hosts(predicate=lambda h: h.raw.technical_name == "bbb")
        assert result == [b]

    def test_filter_combined(self) -> None:
        router_acme = build_enriched(
            host_id="1",
            technical_name="r-acme",
            role="router",
            tags={"client": ["acme"]},
        )
        router_other = build_enriched(
            host_id="2",
            technical_name="r-other",
            role="router",
            tags={"client": ["other"]},
        )
        server_acme = build_enriched(
            host_id="3",
            technical_name="s-acme",
            role="server",
            tags={"client": ["acme"]},
        )
        ctx = TopologyContext(hosts=[router_acme, router_other, server_acme], tree=_make_tree())
        result = ctx.find_hosts(role="router", tag=("client", "acme"))
        assert result == [router_acme]


class TestFindNodes:
    def test_find_by_node_type(self) -> None:
        tree = _make_tree()
        host = HierarchyNode(id="h", label="h", node_type=NodeType.HOST)
        container = HierarchyNode(id="c", label="c", node_type=NodeType.CONTAINER)
        tree.root.children.extend([host, container])
        ctx = TopologyContext(hosts=[], tree=tree)
        result = ctx.find_nodes(node_type=NodeType.CONTAINER)
        ids = {n.id for n in result}
        assert ids == {"root", "c"}

    def test_find_by_predicate(self) -> None:
        tree = _make_tree()
        a = HierarchyNode(id="a", label="alpha", node_type=NodeType.HOST)
        b = HierarchyNode(id="b", label="beta", node_type=NodeType.HOST)
        tree.root.children.extend([a, b])
        ctx = TopologyContext(hosts=[], tree=tree)
        result = ctx.find_nodes(predicate=lambda n: n.label.startswith("a"))
        assert [n.id for n in result] == ["a"]

    def test_no_filters_returns_all(self) -> None:
        tree = _make_tree()
        a = HierarchyNode(id="a", label="a", node_type=NodeType.HOST)
        tree.root.children.append(a)
        ctx = TopologyContext(hosts=[], tree=tree)
        assert {n.id for n in ctx.find_nodes()} == {"root", "a"}


class TestGetNode:
    def test_returns_existing(self) -> None:
        tree = _make_tree()
        a = HierarchyNode(id="a", label="a", node_type=NodeType.HOST)
        tree.root.children.append(a)
        ctx = TopologyContext(hosts=[], tree=tree)
        assert ctx.get_node("a") is a

    def test_returns_none_when_missing(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        assert ctx.get_node("nope") is None


class TestEnsureContainer:
    def test_creates_when_missing(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        with ctx.rule("layer"):
            container = ctx.ensure_container("root", "Russia")
        assert container.node_type == NodeType.CONTAINER
        assert container.label == "Russia"
        assert container in ctx.tree.root.children
        assert container.metadata.applied_rules == ["layer"]
        # And it's now indexed:
        assert ctx.get_node(container.id) is container

    def test_returns_existing_with_same_label(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        first = ctx.ensure_container("root", "Russia")
        second = ctx.ensure_container("root", "Russia")
        assert first is second
        assert len(ctx.tree.root.children) == 1

    def test_distinct_labels_create_distinct_containers(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        ru = ctx.ensure_container("root", "Russia")
        kz = ctx.ensure_container("root", "Kazakhstan")
        assert ru is not kz
        assert {c.id for c in ctx.tree.root.children} == {ru.id, kz.id}

    def test_ensure_container_allows_label_with_slash(self) -> None:
        """Slash-bearing labels (e.g. CIDRs like '10.0.0.0/24') are permitted.

        The id segment is URL-encoded so callers do not have to worry about
        ambiguity in the path-style id grammar; the display label is
        preserved verbatim.
        """
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        container = ctx.ensure_container("root", "10.0.0.0/24")
        assert container.id == "root/10.0.0.0%2F24"
        assert container.label == "10.0.0.0/24"
        # Idempotent — re-call returns the same instance
        again = ctx.ensure_container("root", "10.0.0.0/24")
        assert again is container


class TestEnsureContainerEncoding:
    def test_label_with_slash_is_url_encoded_in_id(self) -> None:
        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("test"):
            container = ctx.ensure_container("root", "10.0.0.0/24")
        assert container.label == "10.0.0.0/24"  # display preserved
        assert container.id == "root/10.0.0.0%2F24"  # `/` is %2F

    def test_label_with_special_characters_is_url_encoded(self) -> None:
        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("test"):
            container = ctx.ensure_container("root", "Site A/B")
        assert container.label == "Site A/B"
        assert container.id == "root/Site%20A%2FB"

    def test_kind_is_stored_on_metadata(self) -> None:
        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("subblocks"):
            container = ctx.ensure_container("root", "10.0.0.0/24", kind="subnet_subblock")
        assert container.metadata.kind == "subnet_subblock"
        assert container.metadata.applied_rules == ["subblocks"]

    def test_existing_container_returned_without_changing_kind(self) -> None:
        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("first"):
            first = ctx.ensure_container("root", "Moscow", kind="city")
        with ctx.rule("second"):
            second = ctx.ensure_container("root", "Moscow", kind="DIFFERENT")
        assert first is second
        assert second.metadata.kind == "city"


class TestAddNode:
    def test_appends_to_parent_and_indexes(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        node = HierarchyNode(id="h1", label="h1", node_type=NodeType.HOST)
        with ctx.rule("rule-X"):
            ctx.add_node(node, parent_id="root")
        assert node in ctx.tree.root.children
        assert ctx.get_node("h1") is node
        assert node.metadata.applied_rules == ["rule-X"]

    def test_does_not_duplicate_rule_provenance(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        node = HierarchyNode(
            id="h1",
            label="h1",
            node_type=NodeType.HOST,
            metadata=NodeMetadata(applied_rules=["rule-X"]),
        )
        with ctx.rule("rule-X"):
            ctx.add_node(node, parent_id="root")
        assert node.metadata.applied_rules == ["rule-X"]

    def test_add_node_raises_on_duplicate_id(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        first = HierarchyNode(id="dup", label="first", node_type=NodeType.HOST)
        ctx.add_node(first, parent_id="root")
        second = HierarchyNode(id="dup", label="second", node_type=NodeType.HOST)
        with pytest.raises(ValueError, match="move_node") as excinfo:
            ctx.add_node(second, parent_id="root")
        # Error message mentions the offending id and points to move_node alternative
        assert "dup" in str(excinfo.value)


class TestMoveNode:
    def test_moves_between_parents(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        a = ctx.ensure_container("root", "A")
        b = ctx.ensure_container("root", "B")
        host = HierarchyNode(id="h", label="h", node_type=NodeType.HOST)
        ctx.add_node(host, parent_id=a.id)
        with ctx.rule("relocate"):
            ctx.move_node("h", b.id)
        assert host not in a.children
        assert host in b.children
        assert "relocate" in host.metadata.applied_rules

    def test_move_node_when_source_has_no_parent(self) -> None:
        """A node present in the index but not in any parent's children list
        can still be reparented without crashing.

        This case is hard to construct via the public API (since `add_node`
        always sets up the parent/child relationship) — we directly inject
        the orphan into the index to exercise the `if old_parent is not None:`
        guard in `move_node`.
        """
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        target = ctx.ensure_container("root", "Target")
        orphan = HierarchyNode(id="orphan", label="orphan", node_type=NodeType.HOST)
        # Inject directly into index without ever adding it as a child anywhere
        ctx._node_index["orphan"] = orphan
        ctx.move_node("orphan", target.id)
        assert orphan in target.children
        assert ctx.get_node("orphan") is orphan


class TestCreateReference:
    def test_creates_reference_node(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        source = HierarchyNode(id="src", label="Source", node_type=NodeType.HOST)
        ctx.add_node(source, parent_id="root")
        other = ctx.ensure_container("root", "Other")
        with ctx.rule("link"):
            ref = ctx.create_reference("src", other.id)
        assert ref.node_type == NodeType.REFERENCE
        assert ref.label == "Source"
        assert ref.metadata.source_node_id == "src"
        assert ref in other.children
        assert "link" in ref.metadata.applied_rules

    def test_idempotent_per_parent(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        source = HierarchyNode(id="src", label="Source", node_type=NodeType.HOST)
        ctx.add_node(source, parent_id="root")
        other = ctx.ensure_container("root", "Other")
        first = ctx.create_reference("src", other.id)
        second = ctx.create_reference("src", other.id)
        assert first is second
        assert len([c for c in other.children if c.node_type == NodeType.REFERENCE]) == 1

    def test_create_reference_rejects_at_in_source_id(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        # Inject a node with a problematic id directly into the index
        bad = HierarchyNode(id="weird@id", label="bad", node_type=NodeType.HOST)
        ctx._node_index["weird@id"] = bad
        parent = ctx.ensure_container("root", "Parent")
        with pytest.raises(ValueError, match="@"):
            ctx.create_reference("weird@id", parent.id)

    def test_create_reference_rejects_at_in_parent_id(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        source = HierarchyNode(id="src", label="Source", node_type=NodeType.HOST)
        ctx.add_node(source, parent_id="root")
        # Inject a parent container with a problematic id directly into the index
        weird_parent = HierarchyNode(id="weird@parent", label="weird", node_type=NodeType.CONTAINER)
        ctx._node_index["weird@parent"] = weird_parent
        with pytest.raises(ValueError, match="@"):
            ctx.create_reference("src", "weird@parent")


class TestAddLink:
    def test_appends_link_with_provenance(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        in_metric = ItemRef(item_id="1", technical_host="h1", key="net.in")
        out_metric = ItemRef(item_id="2", technical_host="h1", key="net.out")
        with ctx.rule("connect"):
            ctx.add_link(
                source_id="a",
                target_id="b",
                in_metric=in_metric,
                out_metric=out_metric,
                lca_node_id="root",
            )
        assert len(ctx.tree.links) == 1
        link = ctx.tree.links[0]
        assert link.source_id == "a"
        assert link.target_id == "b"
        assert link.in_metric is in_metric
        assert link.out_metric is out_metric
        assert link.lca_node_id == "root"
        assert link.applied_rules == ["connect"]

    def test_link_without_metrics(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        ctx.add_link(source_id="a", target_id="b")
        assert len(ctx.tree.links) == 1
        link = ctx.tree.links[0]
        assert link.in_metric is None
        assert link.out_metric is None
        assert link.lca_node_id == ""
        assert link.label_placement == LabelPlacement.NONE

    def test_add_link_with_label_placement(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        ctx.add_link(
            source_id="a",
            target_id="b",
            label_placement=LabelPlacement.LINK_LINE,
        )
        assert len(ctx.tree.links) == 1
        assert ctx.tree.links[0].label_placement == LabelPlacement.LINK_LINE


class TestRemoveNode:
    def test_removes_from_parent_and_index(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        node = HierarchyNode(id="h", label="h", node_type=NodeType.HOST)
        ctx.add_node(node, parent_id="root")
        ctx.remove_node("h")
        assert ctx.get_node("h") is None
        assert node not in ctx.tree.root.children

    def test_remove_missing_is_noop(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        ctx.remove_node("does-not-exist")  # Should not raise
        assert ctx.get_node("does-not-exist") is None


class TestInitialIndexing:
    def test_indexes_pre_existing_tree(self) -> None:
        tree = _make_tree()
        host = HierarchyNode(id="pre", label="pre", node_type=NodeType.HOST)
        tree.root.children.append(host)
        ctx = TopologyContext(hosts=[], tree=tree)
        assert ctx.get_node("pre") is host
        assert ctx.get_node("root") is tree.root


class TestParentOf:
    def test_returns_parent_node(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        container = ctx.ensure_container("root", "A")
        host = HierarchyNode(id="h", label="h", node_type=NodeType.HOST)
        ctx.add_node(host, parent_id=container.id)
        parent = ctx.parent_of("h")
        assert parent is container

    def test_returns_none_for_root(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        assert ctx.parent_of("root") is None

    def test_returns_none_for_unknown_id(self) -> None:
        ctx = TopologyContext(hosts=[], tree=_make_tree())
        assert ctx.parent_of("does-not-exist") is None


def _ctx_with_two_nodes() -> TopologyContext:
    a = HierarchyNode(id="a", label="A", node_type=NodeType.HOST)
    b = HierarchyNode(id="b", label="B", node_type=NodeType.INTERNET)
    root = HierarchyNode(id="root", label="root", node_type=NodeType.CONTAINER, children=[a, b])
    return TopologyContext(hosts=[], tree=TopologyTree(root=root, links=[]))


def test_find_link_returns_existing_link() -> None:
    ctx = _ctx_with_two_nodes()
    ctx.add_link("a", "b", label_placement=LabelPlacement.LINK_LINE)
    link = ctx.find_link("a", "b")
    assert link is not None
    assert link.source_id == "a"
    assert link.target_id == "b"


def test_find_link_returns_none_when_missing() -> None:
    ctx = _ctx_with_two_nodes()
    assert ctx.find_link("a", "b") is None


def test_find_link_directional() -> None:
    ctx = _ctx_with_two_nodes()
    ctx.add_link("a", "b")
    assert ctx.find_link("a", "b") is not None
    assert ctx.find_link("b", "a") is None


def test_add_link_label_override_default_empty() -> None:
    from zabbix_automap.contracts import HierarchyNode, NodeType, TopologyTree
    from zabbix_automap.topology.context import TopologyContext

    tree = TopologyTree(root=HierarchyNode(id="root", label="r", node_type=NodeType.CONTAINER))
    ctx = TopologyContext(hosts=[], tree=tree)
    ctx.add_link(source_id="a", target_id="b")

    assert ctx.tree.links[0].label_override == ""


def test_add_link_label_override_passes_through() -> None:
    from zabbix_automap.contracts import HierarchyNode, NodeType, TopologyTree
    from zabbix_automap.topology.context import TopologyContext

    tree = TopologyTree(root=HierarchyNode(id="root", label="r", node_type=NodeType.CONTAINER))
    ctx = TopologyContext(hosts=[], tree=tree)
    ctx.add_link(source_id="a", target_id="b", label_override="10.0.0.50")

    assert ctx.tree.links[0].label_override == "10.0.0.50"
