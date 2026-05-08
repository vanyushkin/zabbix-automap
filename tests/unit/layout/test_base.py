"""Tests for the LayoutAlgorithm Protocol.

The Protocol is structurally typed — any object exposing a ``name: str`` and
``compute(tree, capabilities) -> LayoutResult`` satisfies it at runtime via
``isinstance`` because the Protocol is decorated ``@runtime_checkable``.
"""

from __future__ import annotations

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LayoutResult,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.layout.base import LayoutAlgorithm


class _StubAlgorithm:
    name = "stub"

    def compute(self, tree: TopologyTree, capabilities: RendererCapabilities) -> LayoutResult:
        del capabilities
        return LayoutResult(
            tree=tree,
            canvas=Geometry(x=0, y=0, width=100, height=100),
            icon_size=48,
            scale=1.0,
        )


class _MissingNameAlgorithm:
    def compute(self, tree: TopologyTree, capabilities: RendererCapabilities) -> LayoutResult:
        del capabilities
        return LayoutResult(
            tree=tree,
            canvas=Geometry(x=0, y=0, width=100, height=100),
            icon_size=48,
            scale=1.0,
        )


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=True,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=False,
        supports_explicit_layout=True,
    )


def test_stub_satisfies_protocol() -> None:
    assert isinstance(_StubAlgorithm(), LayoutAlgorithm)


def test_missing_name_does_not_satisfy_protocol() -> None:
    # runtime_checkable Protocols only check method/attr presence, but `name` is
    # a required class-level attribute on LayoutAlgorithm, so a class missing it
    # must not satisfy the Protocol.
    assert not isinstance(_MissingNameAlgorithm(), LayoutAlgorithm)


def test_stub_compute_returns_layout_result() -> None:
    algo = _StubAlgorithm()
    tree = TopologyTree(root=HierarchyNode(id="root", label="r", node_type=NodeType.CONTAINER))
    result = algo.compute(tree, _caps())
    assert isinstance(result, LayoutResult)
    assert result.tree is tree
    assert result.icon_size == 48


def test_default_padding_is_56() -> None:
    """Block C added 4-line host labels; default padding bumped from 40 to 56
    so neighbours don't crowd the new metric portion."""
    from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm

    layout = AdaptiveLayoutAlgorithm()
    assert layout._padding == 56


def test_default_label_below_icon_px_is_64() -> None:
    """4-line host labels need ~64 px reserved below each icon."""
    from zabbix_automap.contracts import RendererCapabilities

    caps = RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=True,
        supports_explicit_layout=True,
    )
    assert caps.label_below_icon_px == 64
