"""StagedSearchStrategy -- default 2-stage iterative layout search.

Stage 1: enumerate layout candidates with gap_fill routing.
  - Anchor + (max_columns × lane_strategy) base grid (10 candidates).
  - F-14: heuristic-anchored extra-dimension probes
    (padding_multiplier=1.5, plus alt canvas_strategy on client scope).
  Keep top-K=3 by score.
Stage 2: for each top-K, escalate routing (gap_fill -> lane_track -> astar).
  - F-14: when escalating to astar, try both ``cell_size_ratio`` values.
Early-exit on score <= budget.early_exit_score. Plateau detection is
opt-in via ``budget.plateau_iterations``: 0 disables it (preserving the
historical bounded-stage behaviour), >0 enables it with that threshold.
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
from zabbix_automap.contracts.pareto import pareto_front
from zabbix_automap.contracts.scoring import CanvasTarget, ScoringGeometry
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder
from zabbix_automap.layout.search.base import Scope
from zabbix_automap.routing import ROUTERS
from zabbix_automap.routing._label_relocate import relocate_overlapping_labels
from zabbix_automap.routing.astar import AStarRoutingStrategy
from zabbix_automap.routing.base import EdgeRouter
from zabbix_automap.routing.hybrid import HybridRoutingStrategy

LaneStrategy = Literal["dense", "reserved"]
CanvasStrategy = Literal["fit_to_content", "fit_to_screen"]


def _pair_is_valid(lane_strategy: LaneStrategy, routing_name: str) -> bool:
    """LaneTrack requires lane_strategy='reserved'; AStar/GapFill accept either."""
    return not (routing_name == "lane_track" and lane_strategy == "dense")


_TOP_K = 3
_LANE_STRATEGIES: tuple[LaneStrategy, ...] = ("dense", "reserved")

# F-14: expanded search dimensions. Two values each so the combinatorial
# blow-up stays bounded; the heuristic-anchored Stage 1 enumeration trims
# the grid further (see :func:`StagedSearchStrategy._stage1`).
_PADDING_MULTIPLIER_CHOICES: tuple[float, ...] = (1.0, 1.5)
_ASTAR_CELL_SIZE_CHOICES: tuple[int, ...] = (8, 16)
# F-17: A* bend-penalty choices. Lower bend_penalty → more zigzag →
# more waypoints → diverse paths that sidestep co-linear sharing
# (the F-16 ``edge_overlap`` penalty pushes the scorer to prefer these).
# Default 2 matches AStarRoutingStrategy.bend_penalty's historical value;
# adding 1 gives the search a knob to bend more freely when corridor
# congestion is the dominant cost.
_ASTAR_BEND_PENALTY_CHOICES: tuple[int, ...] = (1, 2)

# AdaptiveLayoutAlgorithm's default ``padding`` (kept in sync with
# ``adaptive.AdaptiveLayoutAlgorithm.__init__``). Multiplied by
# ``_LayoutParams.padding_multiplier`` to derive the actual padding for a
# candidate (F-14).
_BASE_PADDING_PX = 56


@dataclass(frozen=True)
class _LayoutParams:
    """Strongly typed layout configuration for a single search candidate."""

    max_columns: int
    lane_strategy: LaneStrategy
    canvas_strategy: CanvasStrategy = "fit_to_screen"
    # F-14: scales the layout's base padding (default 56 px). Larger
    # multiplier = more breathing room between labels. Helps when
    # fit_to_screen scaling compresses a topology with long labels into
    # a too-tight grid.
    padding_multiplier: float = 1.0
    # F-14: A* grid cell-size ratio. Smaller ratio = finer grid = more
    # waypoints and more diverse paths (at higher search cost).
    astar_cell_size_ratio: int = 8
    # F-17: A* bend penalty. Lower = more zigzag (more waypoints) which
    # the F-16 edge_overlap term often prefers because parallel routes
    # are less likely to lie on top of each other when forced to bend
    # around obstacles. Default 2 matches the historical
    # AStarRoutingStrategy default.
    astar_bend_penalty: int = 2
    # C3: container packing density ∈ [0.4, 1.0]. Controls how tightly
    # children are packed inside containers by scaling the inter-cell
    # padding. 1.0 = today's tight grid (identity / regression-safe
    # default); 0.4 = 1.6× padding (more breathing room). SmartSearch
    # perturbs this dimension; StagedSearch always uses 1.0.
    container_pack_density: float = 1.0

    def as_tuple(self) -> tuple[tuple[str, object], ...]:
        """Serialise to the ``(key, value)`` tuple form used by ``IterationCandidate``."""
        return (
            ("max_columns", self.max_columns),
            ("lane_strategy", self.lane_strategy),
            ("canvas_strategy", self.canvas_strategy),
            ("padding_multiplier", self.padding_multiplier),
            ("astar_cell_size_ratio", self.astar_cell_size_ratio),
            ("astar_bend_penalty", self.astar_bend_penalty),
            ("container_pack_density", self.container_pack_density),
        )


def _make_router(
    name: str,
    *,
    params: _LayoutParams,
    use_cache: bool = True,
) -> EdgeRouter:
    cls = ROUTERS.get(name)
    if cls is None:
        raise ValueError(f"unknown routing strategy: {name}")
    if cls is AStarRoutingStrategy:
        return AStarRoutingStrategy(
            cell_size_ratio=params.astar_cell_size_ratio,
            bend_penalty=params.astar_bend_penalty,
            use_cache=use_cache,
        )
    if cls is HybridRoutingStrategy:
        return HybridRoutingStrategy(
            astar_cell_size_ratio=params.astar_cell_size_ratio,
            astar_bend_penalty=params.astar_bend_penalty,
        )
    return cls()


# All routing strategy names known to the search loop. Smart's perturbation
# cycles through these; Staged uses ``_ROUTING_ESCALATION`` for stage 2.
_ROUTING_NAMES: tuple[str, ...] = ("gap_fill", "lane_track", "astar", "hybrid")

# Stage-2 routing escalation ladder (gap_fill is already evaluated in stage 1).
_ROUTING_ESCALATION: tuple[str, ...] = ("lane_track", "astar", "hybrid")


def _scope_canvas_strategy(scope: Scope, *, is_variant: bool = False) -> CanvasStrategy:
    """Pick canvas_strategy per scope (mirrors NoSearchStrategy historical defaults).

    - ``client``: ``fit_to_screen`` — per-client maps stay compact so many of
      them fit on one viewport.
    - ``admin`` / ``unscoped``: ``fit_to_content`` — overview maps need the
      canvas to grow with the topology, otherwise large fixtures get clamped
      into a too-small box and exhibit icon overlap + crossing explosions.

    When ``is_variant`` is True (caller is a multi-variant scope), always use
    ``fit_to_screen`` so the variant's configured canvas is honoured.  Otherwise
    fall back to the historical scope-based default.
    """
    if is_variant or scope == "client":
        return "fit_to_screen"
    return "fit_to_content"


def _scope_canvas_choices(scope: Scope, *, is_variant: bool = False) -> tuple[CanvasStrategy, ...]:
    """F-14: which canvas strategies Stage 1 may probe for each scope.

    For ``client`` we now allow ``fit_to_content`` as an experimental
    extra: when per-client topologies have long labels, ``fit_to_screen``
    may compress them into a too-small canvas with high label overlap.
    Letting the canvas grow can preserve readability without sacrificing
    crossings. Admin/unscoped already use ``fit_to_content`` exclusively
    — there is no point adding ``fit_to_screen`` for those scopes since
    overview maps must grow with the topology.

    When ``is_variant`` is True, only ``fit_to_screen`` is offered — the
    variant's canvas dimensions are explicit user intent and must not be
    substituted with a content-derived canvas.
    """
    if is_variant:
        return ("fit_to_screen",)
    if scope == "client":
        return ("fit_to_screen", "fit_to_content")
    return ("fit_to_content",)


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
    """Two-stage search: enumerate layout params, then escalate routing on the top-K."""

    name: str = "staged"
    use_cache: bool = True
    is_variant: bool = False
    # M1: when set, forces this exact canvas_strategy regardless of scope /
    # is_variant defaults.  ``None`` (default) preserves legacy behaviour.
    canvas_strategy_override: CanvasStrategy | None = None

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
        """Run Stage 1 layout enumeration, then Stage 2 routing escalation; pick the best."""
        if budget is None:
            raise ValueError("StagedSearchStrategy.search: budget is required")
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
        # Plateau detection is opt-in: plateau_iterations=0 keeps the
        # original bounded-stage behaviour (Stage 1 ~13 candidates, Stage 2
        # _TOP_K * routing escalations — both capped by max_iterations).
        # plateau_iterations>0 enables the streak check, matching Smart.
        # The default SearchBudget(plateau_iterations=5) enables it across
        # all three strategies uniformly.
        ctx.stop.plateau_enabled = budget.plateau_iterations > 0
        stage1 = self._stage1(ctx)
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
        return _build_result(
            ctx.history,
            stopped=stopped,
            wall_clock_seconds=time.monotonic() - ctx.start_time,
        )

    def _stage1(self, ctx: _SearchContext) -> list[IterationCandidate]:
        n_root = len([c for c in ctx.tree.root.children if c.node_type != NodeType.GATEWAY])
        if n_root == 0:
            n_root = 1
        target_cols = max(1, math.ceil(math.sqrt(n_root * ctx.canvas.aspect_ratio)))
        col_candidates = sorted({max(1, target_cols + delta) for delta in (-2, -1, 0, 1, 2)})
        # M1: explicit override wins; fall back to scope-based default.
        canvas_strategy = (
            self.canvas_strategy_override
            if self.canvas_strategy_override is not None
            else _scope_canvas_strategy(ctx.scope, is_variant=self.is_variant)
        )
        produced: list[IterationCandidate] = []
        evaluated_keys: set[tuple[tuple[str, object], ...]] = set()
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
        evaluated_keys.add(anchor_params.as_tuple())
        # Base grid: vary (max_columns × lane_strategy) at default padding +
        # default scope canvas. Mirrors the pre-F-14 behaviour exactly so
        # any benefit from new dimensions is purely additive.
        for cols in col_candidates:
            for lane in _LANE_STRATEGIES:
                if ctx.should_stop():
                    return produced
                params = _LayoutParams(
                    max_columns=cols,
                    lane_strategy=lane,
                    canvas_strategy=canvas_strategy,
                )
                key = params.as_tuple()
                if key in evaluated_keys:
                    continue  # already evaluated (anchor or duplicate)
                evaluated_keys.add(key)
                cand = ctx.evaluate(params=params, routing_name="gap_fill")
                produced.append(cand)
        # F-14: targeted extra-dimension probes around the heuristic anchor.
        # We deliberately do NOT cross-product these with the full base grid
        # (would be 5 × 2 × 2 × 2 = 40 layout candidates and blow the
        # default 16-iteration budget). Instead each non-default value of a
        # new dimension is probed once, anchored on the heuristic best slice
        # ``(target_cols, anchor_lane)`` so plateau detection is not tripped
        # by far-corner samples. Ordering: padding_multiplier first
        # (frequent winner on dense topologies), then alternate canvas
        # strategy if the scope allows it.
        anchor_cols = _anchor_max_columns(ctx.scope, n_root)
        anchor_lane = _anchor_lane_strategy(ctx.scope)
        for padding_mult in _PADDING_MULTIPLIER_CHOICES:
            if padding_mult == 1.0:
                continue  # already covered by base grid + anchor
            if ctx.should_stop():
                return produced
            params = _LayoutParams(
                max_columns=anchor_cols,
                lane_strategy=anchor_lane,
                canvas_strategy=canvas_strategy,
                padding_multiplier=padding_mult,
            )
            key = params.as_tuple()
            if key in evaluated_keys:
                continue
            evaluated_keys.add(key)
            produced.append(ctx.evaluate(params=params, routing_name="gap_fill"))
        # M1: when override is set, only the override value is offered (one choice).
        canvas_choices_for_stage1: tuple[CanvasStrategy, ...] = (
            (self.canvas_strategy_override,)
            if self.canvas_strategy_override is not None
            else _scope_canvas_choices(ctx.scope, is_variant=self.is_variant)
        )
        for canvas_alt in canvas_choices_for_stage1:
            if canvas_alt == canvas_strategy:
                continue  # already covered by base grid + anchor
            if ctx.should_stop():
                return produced
            params = _LayoutParams(
                max_columns=anchor_cols,
                lane_strategy=anchor_lane,
                canvas_strategy=canvas_alt,
            )
            key = params.as_tuple()
            if key in evaluated_keys:
                continue
            evaluated_keys.add(key)
            produced.append(ctx.evaluate(params=params, routing_name="gap_fill"))
        return produced

    def _stage2_escalate(self, ctx: _SearchContext, base: IterationCandidate) -> None:
        params = _params_from_tuple(base.layout_params)
        for routing_name in _ROUTING_ESCALATION:
            if ctx.should_stop():
                return
            if not _pair_is_valid(params.lane_strategy, routing_name):
                continue
            # F-14: when escalating to A*, try the non-default cell-size-ratio
            # too. F-17: also probe the non-default bend_penalty so the
            # search can find more-zigzag routes that avoid co-linear
            # sharing. lane_track has neither dimension (fixed grid).
            if routing_name == "astar":
                astar_combos = tuple(
                    (cell, bend)
                    for cell in _ASTAR_CELL_SIZE_CHOICES
                    for bend in _ASTAR_BEND_PENALTY_CHOICES
                )
            else:
                astar_combos = ((params.astar_cell_size_ratio, params.astar_bend_penalty),)
            for cell_ratio, bend_penalty in astar_combos:
                if ctx.should_stop():
                    return
                routed_params = _LayoutParams(
                    max_columns=params.max_columns,
                    lane_strategy=params.lane_strategy,
                    canvas_strategy=params.canvas_strategy,
                    padding_multiplier=params.padding_multiplier,
                    astar_cell_size_ratio=cell_ratio,
                    astar_bend_penalty=bend_penalty,
                )
                cand = ctx.evaluate(params=routed_params, routing_name=routing_name)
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
    # F-14: padding_multiplier and astar_cell_size_ratio default if absent
    # (backward-compat for tuples produced before F-14).
    # F-17: same backward-compat for astar_bend_penalty.
    padding_mult_raw = items.get("padding_multiplier", 1.0)
    if not isinstance(padding_mult_raw, int | float):
        raise TypeError(f"padding_multiplier must be number, got {type(padding_mult_raw)}")
    astar_cell_raw = items.get("astar_cell_size_ratio", 8)
    if not isinstance(astar_cell_raw, int):
        raise TypeError(f"astar_cell_size_ratio must be int, got {type(astar_cell_raw)}")
    astar_bend_raw = items.get("astar_bend_penalty", 2)
    if not isinstance(astar_bend_raw, int):
        raise TypeError(f"astar_bend_penalty must be int, got {type(astar_bend_raw)}")
    # C3: container_pack_density defaults to 1.0 for backward-compat with
    # tuples produced before C3 (those lack the key).
    pack_density_raw = items.get("container_pack_density", 1.0)
    if not isinstance(pack_density_raw, int | float):
        raise TypeError(f"container_pack_density must be number, got {type(pack_density_raw)}")
    return _LayoutParams(
        max_columns=max_cols_raw,
        lane_strategy=lane,
        canvas_strategy=canvas,
        padding_multiplier=float(padding_mult_raw),
        astar_cell_size_ratio=astar_cell_raw,
        astar_bend_penalty=astar_bend_raw,
        container_pack_density=float(pack_density_raw),
    )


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
        """Compute layout + routing for one candidate, score it, and append to history."""
        layout_algo = AdaptiveLayoutAlgorithm(
            lane_strategy=params.lane_strategy,
            canvas_strategy=params.canvas_strategy,
            max_columns=params.max_columns,
            map_width=self.canvas.width,
            map_height=self.canvas.height,
            padding=int(round(_BASE_PADDING_PX * params.padding_multiplier)),
            container_pack_density=params.container_pack_density,
        )
        result: LayoutResult = layout_algo.compute(self.tree, capabilities=self.capabilities)
        router = _make_router(routing_name, params=params, use_cache=self.use_cache)
        result = router.route(result)
        # F-21: post-routing label-relocation pass — if two routed
        # waypoints' labels overlap, insert a 3-waypoint shelf to move
        # one of them perpendicular to the trajectory. No-op if every
        # label is already clear.
        result = relocate_overlapping_labels(result, self.capabilities)
        sg = ScoringGeometryBuilder(self.capabilities).build(result)
        score, metrics, objectives = self.scorer.score(sg, baseline=self.baseline, tree=result.tree)
        if self.baseline is None:
            self.baseline = sg
        cand = IterationCandidate(
            layout=result,
            layout_params=params.as_tuple(),
            routing_strategy=routing_name,
            score=score,
            metrics=metrics,
            objectives=objectives,
        )
        self.history.append(cand)
        if score < self.best_score:
            self.best_score = score
            self.stop.plateau_streak = 0
        else:
            self.stop.plateau_streak += 1
        return cand

    def should_stop(self) -> bool:
        """True when budget (iterations or wall-clock) or plateau has been reached."""
        if len(self.history) >= self.budget.max_iterations:
            self.stop.stop_reason = "wall_clock"
            return True
        if self.stop.plateau_enabled and self.stop.plateau_streak >= self.budget.plateau_iterations:
            self.stop.stop_reason = "plateau"
            return True
        if self.budget.wall_clock_seconds is not None:
            elapsed = time.monotonic() - self.start_time
            if elapsed > self.budget.wall_clock_seconds:
                self.stop.stop_reason = "wall_clock"
                return True
        return False


def _build_result(
    history: list[IterationCandidate],
    *,
    stopped: StoppedReason,
    wall_clock_seconds: float = 0.0,
) -> SearchResult:
    winner = min(history, key=lambda c: c.score)
    warnings: tuple[str, ...] = ()
    if history and all(c.metrics.over_hard_cap for c in history):
        warnings = (
            "all search candidates exceeded canvas hard cap — topology may be too "
            "large for the configured canvas; consider increasing canvas size or "
            "reducing host count",
        )
    return SearchResult(
        winner=winner,
        history=tuple(history),
        stopped_reason=stopped,
        pareto_front=pareto_front(history),
        wall_clock_seconds=wall_clock_seconds,
        warnings=warnings,
    )
