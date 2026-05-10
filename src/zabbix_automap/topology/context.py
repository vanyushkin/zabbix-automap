"""TopologyContext — the DSL for topology rules.

Provides a stateful, high-level mutation API on top of a TopologyTree so that
topology rules can compose without touching tree internals or carrying around
ad-hoc dictionaries of state. Provenance — which rule touched which node or
link — is recorded automatically via the `with ctx.rule(name): ...` context
manager, populating ``NodeMetadata.applied_rules`` / ``TopologyLink.applied_rules``.
"""

from __future__ import annotations

import urllib.parse
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    ItemRef,
    LabelPlacement,
    NodeMetadata,
    NodeType,
    TopologyLink,
    TopologyTree,
)


class TopologyContext:
    """Stateful mutation API shared across topology rules.

    Rules read from ``hosts`` / ``tree`` and mutate ``tree`` via the helper
    methods on this object. The `with ctx.rule(name): ...` block scopes
    provenance recording to the active rule.
    """

    def __init__(self, hosts: list[EnrichedHost], tree: TopologyTree) -> None:
        self.hosts = hosts
        self.tree = tree
        self._active_rule: str = ""
        self._node_index: dict[str, HierarchyNode] = {}
        self._parent_of: dict[str, str | None] = {tree.root.id: None}
        self._index_node(tree.root, parent_id=None)

    def _index_node(self, node: HierarchyNode, *, parent_id: str | None) -> None:
        self._node_index[node.id] = node
        self._parent_of[node.id] = parent_id
        for child in node.children:
            self._index_node(child, parent_id=node.id)

    @contextmanager
    def rule(self, name: str) -> Iterator[None]:
        """Scope subsequent mutations under ``name`` for provenance recording."""
        prev = self._active_rule
        self._active_rule = name
        try:
            yield
        finally:
            self._active_rule = prev

    def find_hosts(
        self,
        *,
        role: str | None = None,
        tag: tuple[str, str] | None = None,
        predicate: Callable[[EnrichedHost], bool] | None = None,
    ) -> list[EnrichedHost]:
        """Filter the enriched host list by role / tag / arbitrary predicate.

        - ``role``: matches ``host.role.value`` (single string).
        - ``tag``: ``("key", "value")`` — matches if ``"value"`` is in
          ``host.raw.tags.get("key", [])`` (multi-valued tag semantics).
        - ``predicate``: arbitrary boolean predicate over an ``EnrichedHost``.
        """
        result = list(self.hosts)
        if role is not None:
            result = [h for h in result if h.role and h.role.value == role]
        if tag is not None:
            tag_key, tag_value = tag
            result = [h for h in result if tag_value in h.raw.tags.get(tag_key, [])]
        if predicate is not None:
            result = [h for h in result if predicate(h)]
        return result

    def find_nodes(
        self,
        *,
        node_type: NodeType | None = None,
        predicate: Callable[[HierarchyNode], bool] | None = None,
    ) -> list[HierarchyNode]:
        """Filter every indexed node by type / arbitrary predicate."""
        result = list(self._node_index.values())
        if node_type is not None:
            result = [n for n in result if n.node_type == node_type]
        if predicate is not None:
            result = [n for n in result if predicate(n)]
        return result

    def get_node(self, node_id: str) -> HierarchyNode | None:
        """Return the node with ``node_id`` or ``None`` if not present."""
        return self._node_index.get(node_id)

    def ensure_container(
        self,
        parent_id: str,
        label: str,
        *,
        kind: str | None = None,
    ) -> HierarchyNode:
        """Return the existing container with ``label`` under ``parent_id`` or create one.

        ``label`` is preserved verbatim for display. The id segment is
        URL-encoded so labels containing ``/``, spaces, or other reserved
        characters never collide with the path-style id grammar
        (``"<parent_id>/<segment>"``).

        ``kind`` is the rule-defined classifier stored on the new node's
        ``NodeMetadata.kind`` so downstream rules can disambiguate
        structurally-similar containers without parsing labels. When the
        container already exists, ``kind`` is ignored — the first creator
        wins.
        """
        parent = self._node_index[parent_id]
        for child in parent.children:
            if child.node_type == NodeType.CONTAINER and child.label == label:
                return child
        safe_segment = urllib.parse.quote(label, safe="")
        node = HierarchyNode(
            id=f"{parent.id}/{safe_segment}",
            label=label,
            node_type=NodeType.CONTAINER,
            metadata=NodeMetadata(
                applied_rules=[self._active_rule] if self._active_rule else [],
                kind=kind,
            ),
        )
        parent.children.append(node)
        self._node_index[node.id] = node
        self._parent_of[node.id] = parent.id
        return node

    def add_node(self, node: HierarchyNode, parent_id: str) -> None:
        """Append ``node`` under ``parent_id`` and record the active rule."""
        if node.id in self._node_index:
            raise ValueError(
                f"Node id {node.id!r} already exists in the topology; "
                f"use move_node() to reparent or pick a unique id"
            )
        parent = self._node_index[parent_id]
        parent.children.append(node)
        if self._active_rule and self._active_rule not in node.metadata.applied_rules:
            node.metadata.applied_rules.append(self._active_rule)
        self._node_index[node.id] = node
        self._parent_of[node.id] = parent_id

    def move_node(self, node_id: str, new_parent_id: str) -> None:
        """Reparent ``node_id`` under ``new_parent_id``, recording the active rule."""
        node = self._node_index[node_id]
        new_parent = self._node_index[new_parent_id]
        old_parent = self.parent_of(node_id)
        # Guard: a node may be in the index without being a child of any
        # parent (e.g. injected during tests, or transiently detached). In
        # that case there is nothing to remove from an old parent.
        if old_parent is not None:
            old_parent.children.remove(node)
        new_parent.children.append(node)
        self._parent_of[node_id] = new_parent_id
        if self._active_rule and self._active_rule not in node.metadata.applied_rules:
            node.metadata.applied_rules.append(self._active_rule)

    def parent_of(self, node_id: str) -> HierarchyNode | None:
        """Return the parent of ``node_id`` or ``None`` for root / orphans / unknown ids.

        O(1) lookup via the inverse parent index maintained by every mutator.
        """
        parent_id = self._parent_of.get(node_id)
        if parent_id is None:
            return None
        return self._node_index.get(parent_id)

    def create_reference(self, source_id: str, parent_id: str) -> HierarchyNode:
        """Create (or return) a REFERENCE node pointing to ``source_id`` under ``parent_id``.

        LCA semantics: the returned reference is a normal tree node — LCA
        between the reference and any other node is computed from tree
        structure alone, NOT followed back to ``source_id``'s ancestor.
        Concretely: ``lca(source_id, reference.id) == lca(source_id, parent_id)``.
        Rules relying on link labels / visual placement at the reference's
        location can therefore link directly to ``reference.id`` and trust
        LCA finalisation to anchor the label where the reference is drawn.
        """
        if "@" in source_id or "@" in parent_id:
            raise ValueError(
                f"Cannot create reference: '@' is reserved as ref-id separator "
                f"(source_id={source_id!r}, parent_id={parent_id!r})"
            )
        source = self._node_index[source_id]
        ref_id = f"ref:{source_id}@{parent_id}"
        if ref_id in self._node_index:
            return self._node_index[ref_id]
        ref = HierarchyNode(
            id=ref_id,
            label=source.label,
            node_type=NodeType.REFERENCE,
            metadata=NodeMetadata(
                source_node_id=source_id,
                applied_rules=[self._active_rule] if self._active_rule else [],
                host=source.metadata.host,
            ),
        )
        self.add_node(ref, parent_id)
        return ref

    def add_link(
        self,
        source_id: str,
        target_id: str,
        in_metric: ItemRef | None = None,
        out_metric: ItemRef | None = None,
        lca_node_id: str = "",
        label_placement: LabelPlacement = LabelPlacement.NONE,
        label_override: str = "",
    ) -> None:
        """Append a TopologyLink to ``tree.links`` with active-rule provenance."""
        link = TopologyLink(
            source_id=source_id,
            target_id=target_id,
            lca_node_id=lca_node_id,
            in_metric=in_metric,
            out_metric=out_metric,
            label_placement=label_placement,
            label_override=label_override,
            applied_rules=[self._active_rule] if self._active_rule else [],
        )
        self.tree.links.append(link)

    def find_link(self, source_id: str, target_id: str) -> TopologyLink | None:
        """Return the first link matching ``(source_id, target_id)`` or None.

        Directional: ``find_link(a, b)`` does not match ``(b, a)``.
        Linear scan over ``tree.links``; acceptable at current cardinalities
        (low hundreds of links per map). Index later if profiling shows hotspots.
        """
        for link in self.tree.links:
            if link.source_id == source_id and link.target_id == target_id:
                return link
        return None

    def remove_node(self, node_id: str) -> None:
        """Remove ``node_id`` from its parent and the internal index. Missing id is a no-op."""
        node = self._node_index.pop(node_id, None)
        if node is None:
            return
        parent = self.parent_of(node_id)
        self._parent_of.pop(node_id, None)
        if parent is not None:
            parent.children.remove(node)
