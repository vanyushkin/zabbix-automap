"""StagedSearchStrategy -- default 2-stage iterative layout search.

Stage 1: enumerate layout candidates (max_columns x lane_strategy) with
gap_fill routing; keep top-K=3 by score.
Stage 2: for each top-K, escalate routing (gap_fill -> lane_track -> astar).
Early-exit on score <= budget.early_exit_score; plateau-exit on
budget.plateau_iterations consecutive non-improving candidates.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Literal

from zabbix_automap.contracts import (
    IterationCandidate,
    LayoutResult,
    NodeType,
    RendererCapabilities,
    SearchBudget,
    SearchResult,
    StoppedReason,
    TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget, ScoringGeometry
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder
from zabbix_automap.layout.search.base import Scope
from zabbix_automap.routing.astar import AStarRoutingStrategy
from zabbix_automap.routing.base import EdgeRouter
from zabbix_automap.routing.gap_fill import GapFillStrategy
from zabbix_automap.routing.lane_track import LaneTrackStrategy

LaneStrategy = Literal["dense", "reserved"]
CanvasStrategy = Literal["fit_to_content", "fit_to_screen"]

_TOP_K = 3
_LANE_STRATEGIES: tuple[LaneStrategy, ...] = ("dense", "reserved")


@dataclass(frozen=True)
class _LayoutParams:
    """Strongly typed layout configuration for a single search candidate."""

    max_columns: int
    lane_strategy: LaneStrategy
    canvas_strategy: CanvasStrategy = "fit_to_screen"

    def as_tuple(self) -> tuple[tuple[str, object], ...]:
        return (
            ("max_columns", self.max_columns),
            ("lane_strategy", self.lane_strategy),
            ("canvas_strategy", self.canvas_strategy),
        )


def _make_router(name: str, *, use_cache: bool = True) -> EdgeRouter:
    if name == "gap_fill":
        return GapFillStrategy()
    if name == "lane_track":
        return LaneTrackStrategy()
    if name == "astar":
        return AStarRoutingStrategy(use_cache=use_cache)
    raise ValueError(f"unknown routing strategy: {name}")


# Stage-2 routing escalation ladder (gap_fill is already evaluated in stage 1).
_ROUTING_ESCALATION: tuple[str, ...] = ("lane_track", "astar")


def _scope_canvas_strategy(scope: Scope) -> CanvasStrategy:
    """Pick canvas_strategy per scope (mirrors NoSearchStrategy historical defaults).

    - ``client``: ``fit_to_screen`` — per-client maps stay compact so many of
      them fit on one viewport.
    - ``admin`` / ``unscoped``: ``fit_to_content`` — overview maps need the
      canvas to grow with the topology, otherwise large fixtures get clamped
      into a too-small box and exhibit icon overlap + crossing explosions.
    """
    if scope == "client":
        return "fit_to_screen"
    return "fit_to_content"


# AdaptiveLayoutAlgorithm's default ``max_columns`` (kept in sync with
# ``adaptive.AdaptiveLayoutAlgorithm.__init__``). Used as the anchor candidate's
# column count — matches what ``NoSearchStrategy`` would have picked.
_ADAPTIVE_DEFAULT_MAX_COLUMNS = 6


def _anchor_max_columns(scope: Scope, n_root: int) -> int:
    """Anchor candidate column count — mirrors ``AdaptiveLayoutAlgorithm`` defaults."""
    del scope, n_root  # both scopes use the adaptive default; included for future tuning
    return _ADAPTIVE_DEFAULT_MAX_COLUMNS


def _anchor_lane_strategy(scope: Scope) -> LaneStrategy:
    """Anchor candidate lane strategy — mirrors ``NoSearchStrategy._historical_choice``.

    Per-client maps were historically rendered with ``dense`` lanes for
    compactness; admin/unscoped overviews used ``reserved`` to give links room.
    """
    if scope == "client":
        return "dense"
    return "reserved"


@dataclass
class StagedSearchStrategy:
    name: str = "staged"
    use_cache: bool = True

    def search(
        self,
        tree: TopologyTree,
        *,
        scope: Scope,
        capabilities: RendererCapabilities,
        canvas: CanvasTarget,
        scorer: GeometryScorer,
        budget: SearchBudget,
    ) -> SearchResult:
        ctx = _SearchContext(
            tree=tree,
            scope=scope,
            capabilities=capabilities,
            canvas=canvas,
            scorer=scorer,
            budget=budget,
            start_time=time.monotonic(),
            use_cache=self.use_cache,
        )
        # Stage 1: enumerate layout candidates with gap_fill routing. Plateau
        # detection is suppressed during Stage 1 — its purpose is to populate
        # the layout-space sample so Stage 2 has something to escalate.
        # Without this guard, a strong anchor candidate followed by a few
        # naturally worse parameter-grid corners would trip the 3-iteration
        # plateau threshold and skip Stage 2 entirely (the escalation pass
        # is where most crossings improvements happen on lane_track / astar
        # fixtures). Plateau and early_exit semantics still apply to Stage 2.
        ctx.stop.plateau_enabled = False
        stage1 = self._stage1(ctx)
        ctx.stop.plateau_enabled = True
        ctx.stop.plateau_streak = 0
        # Pick top-K layouts (best score first).
        top = sorted(stage1, key=lambda c: c.score)[:_TOP_K]
        # Stage 2: escalate routing for each top-K layout.
        for layout_cand in top:
            if ctx.should_stop():
                break
            self._stage2_escalate(ctx, layout_cand)
            if ctx.stop.early_exited:
                break
        stopped: StoppedReason = ctx.stop.stop_reason or "exhausted"
        return _build_result(ctx.history, stopped=stopped)

    def _stage1(self, ctx: _SearchContext) -> list[IterationCandidate]:
        n_root = len([c for c in ctx.tree.root.children if c.node_type != NodeType.GATEWAY])
        if n_root == 0:
            n_root = 1
        target_cols = max(1, math.ceil(math.sqrt(n_root * ctx.canvas.aspect_ratio)))
        col_candidates = sorted({max(1, target_cols + delta) for delta in (-2, -1, 0, 1, 2)})
        canvas_strategy = _scope_canvas_strategy(ctx.scope)
        produced: list[IterationCandidate] = []
        # Anchor candidate: matches NoSearchStrategy's per-scope choice.
        # Kept first so the score history begins at a known-reasonable
        # historical layout — useful when reading iteration logs and as a
        # safety net if every other corner of the parameter grid happens
        # to score poorly. For ``iteration_baseline`` growth-reference
        # scopes (admin/unscoped, F-13), the anchor also seeds
        # ``ctx.baseline`` so subsequent candidates' canvas_growth is
        # measured against a sane historic-baseline geometry rather than
        # a degenerate first sample.
        anchor_params = _LayoutParams(
            max_columns=_anchor_max_columns(ctx.scope, n_root),
            lane_strategy=_anchor_lane_strategy(ctx.scope),
            canvas_strategy=canvas_strategy,
        )
        produced.append(ctx.evaluate(params=anchor_params, routing_name="gap_fill"))
        for cols in col_candidates:
            for lane in _LANE_STRATEGIES:
                if ctx.should_stop():
                    return produced
                params = _LayoutParams(
                    max_columns=cols,
                    lane_strategy=lane,
                    canvas_strategy=canvas_strategy,
                )
                if params == anchor_params:
                    continue  # already evaluated as the baseline anchor
                cand = ctx.evaluate(
                    params=params,
                    routing_name="gap_fill",
                )
                produced.append(cand)
        return produced

    def _stage2_escalate(self, ctx: _SearchContext, base: IterationCandidate) -> None:
        params = _params_from_tuple(base.layout_params)
        for routing_name in _ROUTING_ESCALATION:
            if ctx.should_stop():
                return
            cand = ctx.evaluate(params=params, routing_name=routing_name)
            if cand.score <= ctx.budget.early_exit_score:
                ctx.stop.early_exited = True
                ctx.stop.stop_reason = "early_exit"
                return


def _params_from_tuple(
    layout_params: tuple[tuple[str, object], ...],
) -> _LayoutParams:
    """Reconstruct typed params from the IterationCandidate public form."""
    items = dict(layout_params)
    max_cols_raw = items["max_columns"]
    lane_raw = items["lane_strategy"]
    canvas_raw = items["canvas_strategy"]
    if not isinstance(max_cols_raw, int):
        raise TypeError(f"max_columns must be int, got {type(max_cols_raw)}")
    if lane_raw not in ("dense", "reserved"):
        raise ValueError(f"lane_strategy must be dense|reserved, got {lane_raw!r}")
    if canvas_raw not in ("fit_to_content", "fit_to_screen"):
        raise ValueError(
            f"canvas_strategy must be fit_to_content|fit_to_screen, got {canvas_raw!r}"
        )
    lane: LaneStrategy = "dense" if lane_raw == "dense" else "reserved"
    canvas: CanvasStrategy = "fit_to_content" if canvas_raw == "fit_to_content" else "fit_to_screen"
    return _LayoutParams(max_columns=max_cols_raw, lane_strategy=lane, canvas_strategy=canvas)


@dataclass
class _StopState:
    """Mutable bundle of search-stop state.

    Grouped together so :class:`_SearchContext` stays under the
    too-many-instance-attributes ceiling and so the four fields can be
    reasoned about as a single concept (the search has stopped or wants
    to stop, here is why).
    """

    early_exited: bool = False
    stop_reason: StoppedReason | None = None
    plateau_streak: int = 0
    plateau_enabled: bool = True


@dataclass
class _SearchContext:
    tree: TopologyTree
    scope: Scope
    capabilities: RendererCapabilities
    canvas: CanvasTarget
    scorer: GeometryScorer
    budget: SearchBudget
    start_time: float
    history: list[IterationCandidate] = field(default_factory=list)
    stop: _StopState = field(default_factory=_StopState)
    best_score: float = math.inf
    use_cache: bool = True
    # Set on the first ``evaluate`` call; subsequent iterations reuse it
    # as the canvas-growth reference when the scorer is configured with
    # ``growth_reference='iteration_baseline'`` (admin/unscoped scopes —
    # see F-13). For ``growth_reference='target'`` the scorer ignores the
    # passed baseline; tracking it unconditionally keeps the call shape
    # uniform across scopes.
    baseline: ScoringGeometry | None = None

    def evaluate(
        self,
        *,
        params: _LayoutParams,
        routing_name: str,
    ) -> IterationCandidate:
        layout_algo = AdaptiveLayoutAlgorithm(
            lane_strategy=params.lane_strategy,
            canvas_strategy=params.canvas_strategy,
            max_columns=params.max_columns,
            map_width=self.canvas.width,
            map_height=self.canvas.height,
        )
        result: LayoutResult = layout_algo.compute(self.tree, capabilities=self.capabilities)
        router = _make_router(routing_name, use_cache=self.use_cache)
        result = router.route(result)
        sg = ScoringGeometryBuilder(self.capabilities).build(result)
        score, metrics = self.scorer.score(sg, baseline=self.baseline)
        if self.baseline is None:
            self.baseline = sg
        cand = IterationCandidate(
            layout=result,
            layout_params=params.as_tuple(),
            routing_strategy=routing_name,
            score=score,
            metrics=metrics,
        )
        self.history.append(cand)
        if score < self.best_score:
            self.best_score = score
            self.stop.plateau_streak = 0
        else:
            self.stop.plateau_streak += 1
        return cand

    def should_stop(self) -> bool:
        if len(self.history) >= self.budget.max_iterations:
            self.stop.stop_reason = "budget"
            return True
        if self.stop.plateau_enabled and self.stop.plateau_streak >= self.budget.plateau_iterations:
            self.stop.stop_reason = "plateau"
            return True
        if self.budget.wall_clock_seconds is not None:
            elapsed = time.monotonic() - self.start_time
            if elapsed > self.budget.wall_clock_seconds:
                self.stop.stop_reason = "budget"
                return True
        return False


def _build_result(history: list[IterationCandidate], *, stopped: StoppedReason) -> SearchResult:
    winner = min(history, key=lambda c: c.score)
    return SearchResult(
        winner=winner,
        history=tuple(history),
        stopped_reason=stopped,
    )
