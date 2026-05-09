"""F-6 regression: SmartSearchStrategy() without explicit rng= must be deterministic."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    SearchBudget,
    TopologyLink,
    TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget, ScoreWeights
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.search.smart import SmartSearchStrategy


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=False,
        supports_explicit_layout=True,
        font_char_px=8,
        label_below_icon_px=40,
        container_label_px=24,
    )


def _tree(n: int, hosts_per_city: int = 3) -> TopologyTree:
    cities: list[HierarchyNode] = []
    host_ids: list[str] = []
    for i in range(n):
        children: list[HierarchyNode] = []
        for j in range(hosts_per_city):
            hid = f"h{i}_{j}"
            host_ids.append(hid)
            children.append(
                HierarchyNode(
                    id=hid,
                    label=hid,
                    node_type=NodeType.HOST,
                    children=[],
                    metadata=NodeMetadata(),
                )
            )
        cities.append(
            HierarchyNode(
                id=f"c{i}",
                label=f"c{i}",
                node_type=NodeType.CONTAINER,
                children=children,
                metadata=NodeMetadata(),
            )
        )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=list(cities),
        metadata=NodeMetadata(),
    )
    # Add some inter-city links to widen the parameter-space variance.
    links: list[TopologyLink] = []
    for i in range(len(host_ids) - 1):
        links.append(
            TopologyLink(
                source_id=host_ids[i],
                target_id=host_ids[(i + 3) % len(host_ids)],
                lca_node_id="root",
                in_metric=None,
                out_metric=None,
            )
        )
    return TopologyTree(root=root, links=links)


def test_smart_default_rng_is_deterministic() -> None:
    """Two SmartSearchStrategy() invocations on identical input must produce
    the same winner. Time-seeded default RNG made smart non-deterministic
    in production; this regression test pins the deterministic-default fix."""
    tree = _tree(8, hosts_per_city=4)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    budget = SearchBudget(max_iterations=64)

    a = SmartSearchStrategy().search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=budget,
    )
    b = SmartSearchStrategy().search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=budget,
    )
    assert a.winner.score == b.winner.score
    assert a.winner.layout_params == b.winner.layout_params
    assert a.winner.routing_strategy == b.winner.routing_strategy

    # The exploration trajectory itself must also be deterministic — production
    # consumes RenderPlan.descriptor coordinates derived from the chosen
    # candidate's full LayoutResult, so any drift in the search trajectory
    # leaks into observable map output even when winner-by-score happens to
    # tie. Capture the history's parameter/routing/score signature.
    sig_a = tuple((c.score, c.layout_params, c.routing_strategy) for c in a.history)
    sig_b = tuple((c.score, c.layout_params, c.routing_strategy) for c in b.history)
    assert sig_a == sig_b
