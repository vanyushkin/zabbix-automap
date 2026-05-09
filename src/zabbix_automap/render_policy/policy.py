"""RenderPolicy — translates LayoutResult to RenderPlan via configured rules.

Pure data transformation: NO API calls, NO side effects. Given a
``RenderPolicyConfig`` and a ``LayoutResult``, the policy produces a
``RenderPlan`` of element/link visuals that downstream renderers can
execute against any concrete monitoring backend.
"""

from __future__ import annotations

from collections.abc import Iterator

from zabbix_automap.config.render_policy import (
    ElementRule,
    LinkRule,
    RenderPolicyConfig,
)
from zabbix_automap.contracts import (
    ElementVisual,
    HierarchyNode,
    LayoutResult,
    LinkVisual,
    MapDescriptor,
    NodeType,
    RendererCapabilities,
    RenderPlan,
    TopologyLink,
)
from zabbix_automap.render_policy.matchers import ElementMatcher, LinkMatcher
from zabbix_automap.render_policy.templating import render_label


class RenderPolicy:
    """Builds a RenderPlan from a LayoutResult per the configured policy."""

    def __init__(self, config: RenderPolicyConfig, capabilities: RendererCapabilities) -> None:
        self._config = config
        self._caps = capabilities

    def build_plan(self, layout: LayoutResult, map_name: str) -> RenderPlan:
        """Build a RenderPlan: pick element/link visuals per the configured rules."""
        nodes = list(self._walk(layout.tree.root))
        node_index: dict[str, HierarchyNode] = {n.id: n for n in nodes}

        elements: dict[str, ElementVisual] = {}
        for node in nodes:
            if node.id == "root":
                continue
            elements[node.id] = self._element_visual(node)

        links: dict[tuple[str, str], LinkVisual] = {}
        for link in layout.tree.links:
            source = node_index.get(link.source_id)
            target = node_index.get(link.target_id)
            if source is None or target is None:
                continue
            links[(link.source_id, link.target_id)] = self._link_visual(link, source, target)

        return RenderPlan(
            descriptor=MapDescriptor(
                name=map_name,
                dimensions=layout.canvas,
                automap_marker=self._config.automap_marker,
            ),
            layout=layout,
            element_visuals=elements,
            link_visuals=links,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _walk(self, node: HierarchyNode) -> Iterator[HierarchyNode]:
        yield node
        for child in node.children:
            yield from self._walk(child)

    def _element_visual(self, node: HierarchyNode) -> ElementVisual:
        rule = self._find_element_rule(node)
        ctx = self._element_context(node)
        in_ref = node.metadata.host_metrics.get("in") if node.metadata.host_metrics else None
        out_ref = node.metadata.host_metrics.get("out") if node.metadata.host_metrics else None

        if rule is not None:
            label = render_label(rule.visual.label_template, ctx)
            icon_id = rule.visual.icon_id or self._icon_id(node)
            metric_template = rule.visual.metric_template if (in_ref and out_ref) else ""
            return ElementVisual(
                icon_id=icon_id,
                label_text=label,
                background_color=rule.visual.background_color,
                border_color=rule.visual.border_color,
                icon_off=rule.visual.icon_off,
                icon_disabled=rule.visual.icon_disabled,
                icon_maintenance=rule.visual.icon_maintenance,
                in_metric=in_ref,
                out_metric=out_ref,
                metric_template=metric_template,
            )

        return ElementVisual(
            icon_id=self._icon_id(node),
            label_text=render_label(self._config.default_label_template, ctx),
        )

    def _element_context(self, node: HierarchyNode) -> dict[str, str]:
        ctx: dict[str, str] = {"label": node.label}
        host = node.metadata.host
        if host is not None:
            ctx["name"] = host.raw.display_name
            iface = next((i for i in host.raw.interfaces if i.is_main), None)
            if iface is not None:
                ctx["ip"] = iface.ip
        if node.node_type == NodeType.LOCALNET:
            parts = node.label.split("\n")
            if len(parts) > 1:
                ctx["subnet"] = parts[1]
        if node.node_type == NodeType.WAYPOINT:
            ctx["label_text"] = node.metadata.extra.get("label_text", "")
        return ctx

    def _link_visual(
        self,
        link: TopologyLink,
        source: HierarchyNode,
        target: HierarchyNode,
    ) -> LinkVisual:
        rule = self._find_link_rule(link, source, target)
        ctx = self._link_context(link, source, target)
        # F-20 dedup: routed segments inherit the parent link's
        # ``applied_rules`` (so the matcher still fires on the parent rule
        # and we get the right line style), but the label and metric must
        # render only on the label-bearing waypoint element. Otherwise
        # ``vpn_localnet_dashed`` paints "VPN" on every segment of a
        # routed chain (2 for lane_track, N+1 for astar) — visible to
        # the user as duplicated VPN labels along a single dashed link.
        is_routed_segment = "edge_router" in link.applied_rules

        if rule is not None:
            if is_routed_segment:
                return LinkVisual(
                    label_text="",
                    style=rule.visual.style,
                    in_metric=None,
                    out_metric=None,
                    metric_template="",
                )
            label_text = link.label_override or render_label(rule.visual.label_template, ctx)
            return LinkVisual(
                label_text=label_text,
                style=rule.visual.style,
                in_metric=link.in_metric,
                out_metric=link.out_metric,
                metric_template=rule.visual.metric_template,
            )
        return LinkVisual(
            label_text=link.label_override,
            style="solid",
            in_metric=link.in_metric,
            out_metric=link.out_metric,
            metric_template="",
        )

    def _link_context(
        self,
        link: TopologyLink,
        source: HierarchyNode,
        target: HierarchyNode,
    ) -> dict[str, str]:
        del link  # link metadata flows via structured fields, not the template ctx
        return {
            "source_label": source.label,
            "target_label": target.label,
        }

    def _find_element_rule(self, node: HierarchyNode) -> ElementRule | None:
        for rule in self._config.element_rules:
            matcher = ElementMatcher(
                node_type=rule.match_node_type,
                role=rule.match_role,
                kind=rule.match_node_metadata_kind,
                tag_key=rule.match_tag_key,
                tag_value=rule.match_tag_value,
            )
            if matcher.matches(node):
                return rule
        return None

    def _find_link_rule(
        self,
        link: TopologyLink,
        source: HierarchyNode,
        target: HierarchyNode,
    ) -> LinkRule | None:
        for rule in self._config.link_rules:
            matcher = LinkMatcher(
                label_placement=rule.match_label_placement,
                source_node_type=rule.match_source_node_type,
                target_node_type=rule.match_target_node_type,
                applied_rule=rule.match_applied_rule,
            )
            if matcher.matches(link, source, target):
                return rule
        return None

    def _icon_id(self, node: HierarchyNode) -> str:
        host = node.metadata.host
        if host is not None and host.role is not None:
            role_icon = self._config.icons.by_role.get(host.role.value)
            if role_icon is not None:
                return role_icon
        type_icon = self._config.icons.by_node_type.get(node.node_type)
        if type_icon is not None:
            return type_icon
        return self._config.icons.fallback
