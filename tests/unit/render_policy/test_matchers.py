"""Tests for ElementMatcher and LinkMatcher."""

from __future__ import annotations

from tests.fixtures.enriched_hosts import build_enriched
from zabbix_automap.contracts import (
    HierarchyNode,
    LabelPlacement,
    NodeMetadata,
    NodeType,
    TopologyLink,
)
from zabbix_automap.render_policy.matchers import ElementMatcher, LinkMatcher


def _node(
    *,
    node_id: str = "host:1",
    label: str = "n",
    node_type: NodeType = NodeType.HOST,
    host_role: str | None = None,
    tags: dict[str, list[str]] | None = None,
    with_host: bool = True,
) -> HierarchyNode:
    if with_host:
        host = build_enriched(role=host_role, tags=tags)
        metadata = NodeMetadata(host=host)
    else:
        metadata = NodeMetadata(host=None)
    return HierarchyNode(
        id=node_id,
        label=label,
        node_type=node_type,
        metadata=metadata,
    )


def _link(
    *,
    source_id: str = "host:1",
    target_id: str = "host:2",
    label_placement: LabelPlacement = LabelPlacement.NONE,
) -> TopologyLink:
    return TopologyLink(
        source_id=source_id,
        target_id=target_id,
        lca_node_id="root",
        in_metric=None,
        out_metric=None,
        label_placement=label_placement,
    )


# ---------------------------------------------------------------------------
# ElementMatcher
# ---------------------------------------------------------------------------


def test_element_matcher_empty_matches_anything() -> None:
    m = ElementMatcher()
    assert m.matches(_node(node_type=NodeType.HOST))
    assert m.matches(_node(node_type=NodeType.GATEWAY))
    assert m.matches(_node(node_type=NodeType.CONTAINER, with_host=False))


def test_element_matcher_node_type_filter_matches() -> None:
    m = ElementMatcher(node_type=NodeType.GATEWAY)
    assert m.matches(_node(node_type=NodeType.GATEWAY))


def test_element_matcher_node_type_filter_rejects() -> None:
    m = ElementMatcher(node_type=NodeType.GATEWAY)
    assert not m.matches(_node(node_type=NodeType.HOST))


def test_element_matcher_role_filter_matches() -> None:
    m = ElementMatcher(role="router")
    assert m.matches(_node(host_role="router"))


def test_element_matcher_role_filter_rejects() -> None:
    m = ElementMatcher(role="router")
    assert not m.matches(_node(host_role="server"))


def test_element_matcher_role_filter_no_host_returns_false() -> None:
    m = ElementMatcher(role="router")
    assert not m.matches(_node(with_host=False))


def test_element_matcher_tag_key_with_value_matches() -> None:
    m = ElementMatcher(tag_key="env", tag_value="prod")
    assert m.matches(_node(tags={"env": ["prod"]}))


def test_element_matcher_tag_key_with_value_rejects_wrong_value() -> None:
    m = ElementMatcher(tag_key="env", tag_value="prod")
    assert not m.matches(_node(tags={"env": ["dev"]}))


def test_element_matcher_tag_key_alone_matches_any_value() -> None:
    m = ElementMatcher(tag_key="env")
    assert m.matches(_node(tags={"env": ["dev"]}))
    assert m.matches(_node(tags={"env": ["prod"]}))


def test_element_matcher_tag_key_alone_rejects_missing_key() -> None:
    m = ElementMatcher(tag_key="env")
    assert not m.matches(_node(tags={"other": ["x"]}))


def test_element_matcher_tag_key_no_host_returns_false() -> None:
    m = ElementMatcher(tag_key="env")
    assert not m.matches(_node(with_host=False))


def test_element_matcher_multiple_criteria_all_must_match() -> None:
    m = ElementMatcher(node_type=NodeType.HOST, role="router", tag_key="env", tag_value="prod")
    assert m.matches(_node(node_type=NodeType.HOST, host_role="router", tags={"env": ["prod"]}))


def test_element_matcher_multiple_criteria_one_failure_rejects() -> None:
    m = ElementMatcher(node_type=NodeType.HOST, role="router", tag_key="env", tag_value="prod")
    # role mismatch, the rest match
    assert not m.matches(_node(node_type=NodeType.HOST, host_role="server", tags={"env": ["prod"]}))


# ---------------------------------------------------------------------------
# LinkMatcher
# ---------------------------------------------------------------------------


def test_link_matcher_empty_matches_anything() -> None:
    m = LinkMatcher()
    src = _node(node_id="a", node_type=NodeType.HOST)
    dst = _node(node_id="b", node_type=NodeType.GATEWAY)
    assert m.matches(_link(), src, dst)


def test_link_matcher_label_placement_filter() -> None:
    m = LinkMatcher(label_placement=LabelPlacement.LINK_LINE)
    src = _node(node_id="a")
    dst = _node(node_id="b")
    assert m.matches(_link(label_placement=LabelPlacement.LINK_LINE), src, dst)
    assert not m.matches(_link(label_placement=LabelPlacement.NODE), src, dst)


def test_link_matcher_source_node_type_filter() -> None:
    m = LinkMatcher(source_node_type=NodeType.GATEWAY)
    gw = _node(node_id="g", node_type=NodeType.GATEWAY)
    host = _node(node_id="h", node_type=NodeType.HOST)
    assert m.matches(_link(), gw, host)
    assert not m.matches(_link(), host, gw)


def test_link_matcher_target_node_type_filter() -> None:
    m = LinkMatcher(target_node_type=NodeType.INTERNET)
    inet = _node(node_id="i", node_type=NodeType.INTERNET, with_host=False)
    host = _node(node_id="h", node_type=NodeType.HOST)
    assert m.matches(_link(), host, inet)
    assert not m.matches(_link(), inet, host)


def test_link_matcher_multi_criteria_all_must_match() -> None:
    m = LinkMatcher(
        label_placement=LabelPlacement.LINK_LINE,
        source_node_type=NodeType.GATEWAY,
        target_node_type=NodeType.INTERNET,
    )
    gw = _node(node_id="g", node_type=NodeType.GATEWAY)
    inet = _node(node_id="i", node_type=NodeType.INTERNET, with_host=False)
    host = _node(node_id="h", node_type=NodeType.HOST)
    assert m.matches(_link(label_placement=LabelPlacement.LINK_LINE), gw, inet)
    # Right placement, wrong target type
    assert not m.matches(_link(label_placement=LabelPlacement.LINK_LINE), gw, host)
    # Right types, wrong placement
    assert not m.matches(_link(label_placement=LabelPlacement.NODE), gw, inet)


# ---------------------------------------------------------------------------
# ElementMatcher — kind field
# ---------------------------------------------------------------------------


def test_element_matcher_kind_match() -> None:
    node = HierarchyNode(
        id="x",
        label="foo",
        node_type=NodeType.INTERNET,
        metadata=NodeMetadata(kind="internet_cloud"),
    )
    matcher = ElementMatcher(kind="internet_cloud")
    assert matcher.matches(node) is True


def test_element_matcher_kind_mismatch() -> None:
    node = HierarchyNode(
        id="x",
        label="foo",
        node_type=NodeType.INTERNET,
        metadata=NodeMetadata(kind="localnet_cloud"),
    )
    matcher = ElementMatcher(kind="internet_cloud")
    assert matcher.matches(node) is False


def test_element_matcher_kind_none_means_no_filter() -> None:
    node = HierarchyNode(id="x", label="foo", node_type=NodeType.INTERNET)
    matcher = ElementMatcher(node_type=NodeType.INTERNET)
    assert matcher.matches(node) is True
