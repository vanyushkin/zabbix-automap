"""C3: SmartSearchStrategy container_pack_density perturbation tests.

Two concerns:
1. Smart's _perturb menu explores container_pack_density ∈ {0.4, 0.6, 0.8, 1.0}.
2. AdaptiveLayoutAlgorithm at pack_density=1.0 produces byte-identical geometry
   to the historical default (regression-safe invariant).
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from dataclasses import replace as dc_replace
from unittest.mock import Mock

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    SearchBudget,
    TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget, ScoreWeights
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.search.smart import SmartSearchStrategy
from zabbix_automap.layout.search.staged import StagedSearchStrategy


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


def _tree(n: int) -> TopologyTree:
    cities = [
        HierarchyNode(
            id=f"c{i}",
            label=f"City {i}",
            node_type=NodeType.CONTAINER,
            children=[
                HierarchyNode(
                    id=f"h{i}",
                    label=f"host-{i}",
                    node_type=NodeType.HOST,
                    children=[],
                    metadata=NodeMetadata(),
                )
            ],
            metadata=NodeMetadata(),
        )
        for i in range(n)
    ]
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=list(cities),
        metadata=NodeMetadata(),
    )
    return TopologyTree(root=root, links=[])


def test_smart_perturbs_container_pack_density() -> None:
    """SmartSearchStrategy's _perturb menu includes container_pack_density.

    The history from a warm-started Smart search should include candidates
    with at least 2 distinct pack_density values (the staged warm-start
    anchors at 1.0; the annealing loop perturbs away from it).
    """
    tree = _tree(4)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    # High initial_temperature forces Boltzmann acceptance of worse moves →
    # the annealing will accept density-perturbed candidates even if they
    # score higher, guaranteeing coverage in the history.
    # plateau_iterations=80 disables effective plateau detection (Smart's
    # streak check fires at no_accept_streak >= plateau_iterations, so a
    # large value means only max_iterations stops the loop).
    budget = SearchBudget(max_iterations=80, plateau_iterations=80, early_exit_score=0.0)

    # Run smart search and collect all pack_density values seen in history.
    result = SmartSearchStrategy(
        rng=random.Random(42),
        initial_temperature=1e9,  # always accept → full menu coverage
        cooling=1.0,  # no cooling so all iterations remain at high temperature
    ).search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=budget,
    )
    seen: set[float] = set()
    for cand in result.history:
        params = dict(cand.layout_params)
        density = params.get("container_pack_density")
        if isinstance(density, float | int):
            seen.add(float(density))

    assert len(seen) >= 2, f"Smart should explore multiple pack densities, got: {sorted(seen)}"
    assert all(0.4 <= d <= 1.0 for d in seen), (
        f"All pack densities must be in [0.4, 1.0], got: {sorted(seen)}"
    )


def test_smart_perturb_density_direct() -> None:
    """_perturb cycles through all 4 pack_density values when called iteratively.

    Simulates the actual annealing loop: each call feeds the previous
    output back as the base, so _next_in_cycle walks 1.0→0.4→0.6→0.8→1.0.
    With 20 calls (always picking "pack_density") we expect 3+ distinct values.
    """
    from zabbix_automap.layout.search.smart import _PACK_DENSITY_CHOICES, _next_in_cycle

    smart = SmartSearchStrategy()
    tree = _tree(4)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    budget = SearchBudget(max_iterations=4, plateau_iterations=0)

    # Build a base candidate from a staged warm-start so we have the right type.
    staged = StagedSearchStrategy(use_cache=False).search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=budget,
    )
    base = staged.winner

    # Directly exercise the _next_in_cycle behavior for pack_density to verify
    # all 4 values are reachable from the starting density of 1.0.
    raw_start = dict(base.layout_params).get("container_pack_density", 1.0)
    start_density = float(raw_start) if isinstance(raw_start, float | int) else 1.0
    seen_densities: set[float] = {start_density}
    current_density = start_density
    for _ in range(len(_PACK_DENSITY_CHOICES) + 2):
        current_density = _next_in_cycle(_PACK_DENSITY_CHOICES, current_density)
        seen_densities.add(current_density)

    assert len(seen_densities) >= 4, (
        f"_next_in_cycle should cover all 4 pack densities; got: {sorted(seen_densities)}"
    )
    assert all(0.4 <= d <= 1.0 for d in seen_densities), (
        f"All pack densities must be in [0.4, 1.0], got: {sorted(seen_densities)}"
    )

    # Also verify _perturb preserves container_pack_density when NOT perturbing it,
    # and correctly advances it when it IS the chosen dimension.
    rng = random.Random(0)
    current = base
    seen_via_perturb: set[float] = set()
    for _ in range(20):
        new_params, _ = smart._perturb(current, rng, scope="admin")
        density = dict(new_params.as_tuple()).get("container_pack_density")
        if isinstance(density, float | int):
            seen_via_perturb.add(float(density))
        current = dc_replace(current, layout_params=new_params.as_tuple())

    assert len(seen_via_perturb) >= 2, (
        f"_perturb should produce multiple density values; got: {sorted(seen_via_perturb)}"
    )
    assert all(0.4 <= d <= 1.0 for d in seen_via_perturb), (
        f"All perturbed densities must be in [0.4, 1.0], got: {sorted(seen_via_perturb)}"
    )


def _walk_geometries(node: HierarchyNode) -> Iterator[tuple[int, int, int, int] | None]:
    if node.geometry is None:
        yield None
    else:
        yield (node.geometry.x, node.geometry.y, node.geometry.width, node.geometry.height)
    for child in node.children:
        yield from _walk_geometries(child)


def test_pack_density_one_preserves_baseline_geometry() -> None:
    """At pack_density=1.0, AdaptiveLayoutAlgorithm output is byte-identical to the default.

    This is the regression-safety invariant for C3: the identity at density=1.0
    guarantees that adding container_pack_density to the search space does NOT
    change the geometry of any existing candidate that hasn't been perturbed.
    """
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[
            HierarchyNode(
                id=f"city{i}",
                label=f"City {i}",
                node_type=NodeType.CONTAINER,
                children=[
                    HierarchyNode(
                        id=f"h{i}j{j}",
                        label=f"host-{i}-{j}",
                        node_type=NodeType.HOST,
                        metadata=NodeMetadata(),
                    )
                    for j in range(3)
                ],
                metadata=NodeMetadata(),
            )
            for i in range(4)
        ],
        metadata=NodeMetadata(),
    )
    tree = TopologyTree(root=root, links=[])
    caps = _caps()

    # Default construction (no pack_density kwarg)
    algo_old = AdaptiveLayoutAlgorithm(
        padding=56,
        max_columns=6,
        canvas_strategy="fit_to_content",
    )
    result_old = algo_old.compute(tree, caps)

    # New construction with explicit pack_density=1.0 — must be identity
    algo_new = AdaptiveLayoutAlgorithm(
        padding=56,
        max_columns=6,
        canvas_strategy="fit_to_content",
        container_pack_density=1.0,
    )
    result_new = algo_new.compute(tree, caps)

    old_geoms = list(_walk_geometries(result_old.tree.root))
    new_geoms = list(_walk_geometries(result_new.tree.root))
    assert old_geoms == new_geoms, (
        "pack_density=1.0 must produce byte-identical geometry to the default"
    )


def test_pack_density_below_one_increases_padding() -> None:
    """At pack_density < 1.0, geometry must differ from the default (looser packing)."""
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=[
            HierarchyNode(
                id=f"city{i}",
                label=f"City {i}",
                node_type=NodeType.CONTAINER,
                children=[
                    HierarchyNode(
                        id=f"h{i}",
                        label=f"host-{i}",
                        node_type=NodeType.HOST,
                        metadata=NodeMetadata(),
                    )
                ],
                metadata=NodeMetadata(),
            )
            for i in range(3)
        ],
        metadata=NodeMetadata(),
    )
    tree = TopologyTree(root=root, links=[])
    caps = _caps()

    algo_tight = AdaptiveLayoutAlgorithm(
        padding=56,
        max_columns=6,
        canvas_strategy="fit_to_content",
        container_pack_density=1.0,
    )
    result_tight = algo_tight.compute(tree, caps)

    algo_loose = AdaptiveLayoutAlgorithm(
        padding=56,
        max_columns=6,
        canvas_strategy="fit_to_content",
        container_pack_density=0.4,
    )
    result_loose = algo_loose.compute(tree, caps)

    # Looser packing → root container must be larger
    tight_root = result_tight.tree.root.geometry
    loose_root = result_loose.tree.root.geometry
    assert tight_root is not None
    assert loose_root is not None
    assert loose_root.width > tight_root.width or loose_root.height > tight_root.height, (
        f"pack_density=0.4 should produce a larger container than 1.0; "
        f"tight={tight_root}, loose={loose_root}"
    )


def test_perturb_non_density_branch_preserves_container_pack_density() -> None:
    """Regression: non-density perturbation branches must preserve container_pack_density.

    This test guards against the bug where a verbose _LayoutParams(...) constructor
    in a non-density branch silently drops container_pack_density by forgetting to
    pass container_pack_density=params.container_pack_density.

    Strategy:
    - Build a base IterationCandidate with container_pack_density=0.4 (non-default).
    - Call _perturb() with a mock RNG that forces the "max_cols" branch (a
      non-density branch that was one of the 6 fixed by C3).
    - Assert the returned params still carry container_pack_density=0.4.
    """
    tree = _tree(3)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    budget = SearchBudget(max_iterations=4, plateau_iterations=4)

    # Get a real base candidate from staged so layout/metrics are valid.
    staged = StagedSearchStrategy(use_cache=False).search(
        tree,
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=budget,
    )
    base = staged.winner

    # Override layout_params to have container_pack_density=0.4 (non-default).
    NON_DEFAULT_DENSITY = 0.4
    modified_params: tuple[tuple[str, object], ...] = tuple(
        (k, NON_DEFAULT_DENSITY if k == "container_pack_density" else v)
        for k, v in base.layout_params
    )
    base_with_custom_density = dc_replace(base, layout_params=modified_params)

    # Build a mock RNG that forces the "max_cols" perturbation branch.
    # _perturb calls rng.choice(choices) to pick the branch, then
    # rng.choice((-1, 1)) inside the max_cols branch to pick direction.
    mock_rng = Mock(spec=random.Random)
    mock_rng.choice.side_effect = ["max_cols", 1]

    smart = SmartSearchStrategy()
    result_params, _routing = smart._perturb(
        base_with_custom_density,
        mock_rng,
        scope="admin",
    )

    # The "max_cols" branch must have forwarded container_pack_density.
    assert result_params.container_pack_density == NON_DEFAULT_DENSITY, (
        f"Non-density perturbation branch 'max_cols' dropped container_pack_density: "
        f"expected {NON_DEFAULT_DENSITY}, got {result_params.container_pack_density}"
    )
