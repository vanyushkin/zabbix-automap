"""NoSearchStrategy: preserves pre-iterative pipeline behaviour exactly."""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    IterationCandidate,
    NodeType,
    RendererCapabilities,
    SearchBudget,
    SearchResult,
    TopologyTree,
)
from zabbix_automap.contracts.pareto import pareto_front
from zabbix_automap.contracts.scoring import CanvasTarget
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder
from zabbix_automap.layout.search.base import Scope
from zabbix_automap.layout.search.staged import CanvasStrategy
from zabbix_automap.routing._label_relocate import relocate_overlapping_labels
from zabbix_automap.routing.astar import AStarRoutingStrategy
from zabbix_automap.routing.base import EdgeRouter
from zabbix_automap.routing.gap_fill import GapFillStrategy
from zabbix_automap.routing.lane_track import LaneTrackStrategy


class NoSearchStrategy:
    """Single-shot — picks one layout + router by scope/host-count heuristic; never iterates."""

    name = "off"

    def __init__(
        self,
        *,
        astar_host_threshold: int = 100,
        unscoped_routing: str = "lane_track",
        use_cache: bool = True,
        is_variant: bool = False,
        canvas_strategy_override: CanvasStrategy | None = None,
    ) -> None:
        self._astar_threshold = astar_host_threshold
        self._unscoped_routing = unscoped_routing
        self._use_cache = use_cache
        self._is_variant = is_variant
        self._canvas_strategy_override = canvas_strategy_override

    @property
    def use_cache(self) -> bool:
        """Whether per-strategy caches (e.g. A* polyline cache) are enabled."""
        return self._use_cache

    def search(
        self,
        tree: TopologyTree,
        *,
        scope: Scope,
        capabilities: RendererCapabilities,
        canvas: CanvasTarget,
        scorer: GeometryScorer,
        budget: SearchBudget | None,
    ) -> SearchResult:
        """Run the historical single-shot pipeline; ``budget`` is ignored."""
        del budget  # NoSearch never iterates; budget=None or any value is silently accepted.
        host_count = _count_leaves(tree)
        layout, router_name, router = self._historical_choice(
            scope,
            host_count,
            canvas,
        )
        result = layout.compute(tree, capabilities=capabilities)
        result = router.route(result)
        # F-21: spread overlapping link labels (no-op when none collide).
        result = relocate_overlapping_labels(result, capabilities)
        sg = ScoringGeometryBuilder(capabilities).build(result)
        # Single-shot: pass ``baseline=sg`` so iteration_baseline mode
        # scores 1.0 growth (no penalty). target-mode ignores baseline.
        score, metrics, objectives = scorer.score(sg, baseline=sg, tree=result.tree)
        candidate = IterationCandidate(
            layout=result,
            layout_params=(("strategy", "off"),),
            routing_strategy=router_name,
            score=score,
            metrics=metrics,
            objectives=objectives,
        )
        return SearchResult(
            winner=candidate,
            history=(candidate,),
            stopped_reason="no_search",
            pareto_front=pareto_front((candidate,)),
        )

    def _historical_choice(
        self,
        scope: Scope,
        host_count: int,
        canvas: CanvasTarget,
    ) -> tuple[AdaptiveLayoutAlgorithm, str, EdgeRouter]:
        if scope == "client":
            # M1: override may force a different strategy even for client scope.
            client_canvas_strategy: CanvasStrategy = (
                self._canvas_strategy_override
                if self._canvas_strategy_override is not None
                else "fit_to_screen"
            )
            layout = AdaptiveLayoutAlgorithm(
                lane_strategy="dense",
                canvas_strategy=client_canvas_strategy,
                map_width=canvas.width,
                map_height=canvas.height,
            )
            return layout, "gap_fill", GapFillStrategy()
        # M1: explicit override wins over is_variant / scope-based defaults.
        canvas_strategy: CanvasStrategy
        if self._canvas_strategy_override is not None:
            canvas_strategy = self._canvas_strategy_override
        elif self._is_variant:
            canvas_strategy = "fit_to_screen"
        else:
            canvas_strategy = "fit_to_content"
        layout = AdaptiveLayoutAlgorithm(
            lane_strategy="reserved",
            canvas_strategy=canvas_strategy,
            map_width=canvas.width,
            map_height=canvas.height,
        )
        if host_count > self._astar_threshold:
            return layout, "astar", AStarRoutingStrategy(use_cache=self._use_cache)
        if scope == "unscoped" and self._unscoped_routing == "gap_fill":
            return layout, "gap_fill", GapFillStrategy()
        return layout, "lane_track", LaneTrackStrategy()


def _count_leaves(tree: TopologyTree) -> int:
    count = 0

    def _walk(n: HierarchyNode) -> None:
        nonlocal count
        if n.node_type == NodeType.HOST:
            count += 1
        for c in n.children:
            _walk(c)

    _walk(tree.root)
    return count
