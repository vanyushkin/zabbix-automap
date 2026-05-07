"""LayoutAlgorithm Protocol — pluggable layout engines."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from zabbix_automap.contracts import LayoutResult, RendererCapabilities, TopologyTree


@runtime_checkable
class LayoutAlgorithm(Protocol):
    """Computes geometry for a TopologyTree against a renderer's capabilities."""

    name: str

    def compute(self, tree: TopologyTree, capabilities: RendererCapabilities) -> LayoutResult:
        """Compute geometry. Returns LayoutResult with all nodes' geometry populated.

        The returned tree is the SAME tree mutated in place (HierarchyNode.geometry
        set on each node). LayoutResult carries the canvas dimensions, selected
        icon size, and overall scale for the renderer.
        """
        ...
