"""SmartSearchStrategy -- warm-started simulated-annealing-lite over the
discrete (max_columns, lane_strategy, canvas_strategy, padding_multiplier,
astar_cell_size_ratio, routing) parameter space.

Guarantees: warm-start from StagedSearchStrategy means smart.score <=
staged.score for the same input. Perturbation moves one parameter by +/-1
step at a time; acceptance is greedy with a small Boltzmann tail.
"""

from __future__ import annotations

import hashlib
import math
import random
import struct
import time
from dataclasses import dataclass, replace
from typing import TypeVar

from zabbix_automap.contracts import (
    HierarchyNode,
    IterationCandidate,
    RendererCapabilities,
    SearchBudget,
    SearchResult,
    StoppedReason,
    TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.search.base import Scope
from zabbix_automap.layout.search.staged import (
    _ASTAR_BEND_PENALTY_CHOICES,
    _ASTAR_CELL_SIZE_CHOICES,
    _PADDING_MULTIPLIER_CHOICES,
    CanvasStrategy,
    LaneStrategy,
    StagedSearchStrategy,
    _build_result,
    _LayoutParams,
    _pair_is_valid,
    _params_from_tuple,
    _scope_canvas_choices,
    _SearchContext,
)

_ROUTING_NAMES: tuple[str, ...] = ("gap_fill", "lane_track", "astar", "hybrid")

# C3: discrete pack_density choices for SmartSearchStrategy perturbation.
# 1.0 = today's tight grid (identity); lower values add breathing room.
_PACK_DENSITY_CHOICES: tuple[float, ...] = (0.4, 0.6, 0.8, 1.0)

_CycleT = TypeVar("_CycleT")


def _topology_signature(tree: TopologyTree) -> str:
    """Stable string fingerprint of the tree's topology (ids + parent links).

    Geometry is not part of the signature — only structural identity.
    """
    parts: list[str] = []

    def _walk(node: HierarchyNode, path: str) -> None:
        parts.append(f"{path}/{node.id}:{node.node_type.value}")
        for child in node.children:
            _walk(child, f"{path}/{node.id}")

    _walk(tree.root, "")
    parts.append(f"links:{len(tree.links)}")
    return "|".join(parts)


def _default_rng(canvas: CanvasTarget, tree: TopologyTree) -> random.Random:
    """Deterministic seed derived from canvas + topology signature.

    Same (canvas, topology) inputs always yield the same RNG, making
    SmartSearchStrategy reproducible by default. Callers who want
    different exploration paths pass an explicit rng= override.
    """
    sig = hashlib.sha256()
    sig.update(struct.pack("ii", canvas.width, canvas.height))
    sig.update(_topology_signature(tree).encode("utf-8"))
    seed = int.from_bytes(sig.digest()[:8], "big")
    return random.Random(seed)


@dataclass
class SmartSearchStrategy:
    """Warm-started simulated-annealing-lite layout search."""

    name: str = "smart"
    rng: random.Random | None = None
    initial_temperature: float = 1000.0
    cooling: float = 0.85
    use_cache: bool = True
    warm_start_fraction: float = 0.4
    is_variant: bool = False
    # M1: when set, forces this exact canvas_strategy and is forwarded to
    # StagedSearchStrategy warm-start + perturbation.  ``None`` preserves
    # legacy scope-based behaviour.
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
        """Warm-start from staged, then perturb one parameter at a time with a Boltzmann tail."""
        if budget is None:
            raise ValueError("SmartSearchStrategy.search: budget is required")
        rng = self.rng if self.rng is not None else _default_rng(canvas, tree)
        # Derive a partial budget for the Staged warm-start so the remainder
        # is available for Smart's annealing loop.
        warm_budget = budget
        if budget.wall_clock_seconds is not None:
            warm_budget = replace(
                budget,
                wall_clock_seconds=budget.wall_clock_seconds * self.warm_start_fraction,
            )
        # Track the original start so the annealing budget shares the wall-clock
        # with the warm-start (i.e. total Smart wall-clock <= budget.wall_clock_seconds).
        smart_start_time = time.monotonic()
        # Warm-start from staged: guarantees smart.score <= staged.score.
        staged = StagedSearchStrategy(
            use_cache=self.use_cache,
            is_variant=self.is_variant,
            canvas_strategy_override=self.canvas_strategy_override,
        ).search(
            tree,
            scope=scope,
            capabilities=capabilities,
            canvas=canvas,
            scorer=scorer,
            budget=warm_budget,
        )
        history: list[IterationCandidate] = list(staged.history)
        best = staged.winner
        if best.score <= budget.early_exit_score:
            return _build_result(history, stopped="early_exit")
        if len(history) >= budget.max_iterations:
            return _build_result(history, stopped="wall_clock")

        ctx = _SearchContext(
            tree=tree,
            scope=scope,
            capabilities=capabilities,
            canvas=canvas,
            scorer=scorer,
            budget=budget,
            start_time=smart_start_time,
            use_cache=self.use_cache,
        )
        ctx.history = history
        ctx.best_score = best.score

        temperature = self.initial_temperature
        no_accept_streak = 0
        stop_reason: StoppedReason | None = None
        while len(ctx.history) < budget.max_iterations:
            if no_accept_streak >= budget.plateau_iterations:
                stop_reason = "plateau"
                break
            if ctx.should_stop():
                stop_reason = ctx.stop.stop_reason
                break
            params, routing_name = self._perturb(best, rng, scope=scope)
            cand = ctx.evaluate(params=params, routing_name=routing_name)
            delta = cand.score - best.score
            accept = delta < 0 or rng.random() < math.exp(-delta / max(temperature, 1.0))
            if accept:
                best = cand
                no_accept_streak = 0
                if cand.score <= budget.early_exit_score:
                    stop_reason = "early_exit"
                    break
            else:
                no_accept_streak += 1
            temperature *= self.cooling

        return _build_result(ctx.history, stopped=stop_reason or "exhausted")

    def _perturb(
        self,
        current: IterationCandidate,
        rng: random.Random,
        *,
        scope: Scope,
    ) -> tuple[_LayoutParams, str]:
        params = _params_from_tuple(current.layout_params)
        routing = current.routing_strategy
        # M1: when override is set, restrict canvas choices to the single override
        # value so perturbation never flips away from the explicit user intent.
        canvas_choices: tuple[CanvasStrategy, ...] = (
            (self.canvas_strategy_override,)
            if self.canvas_strategy_override is not None
            else _scope_canvas_choices(scope, is_variant=self.is_variant)
        )
        # F-14: include the new dimensions in the perturbation menu. We
        # exclude "canvas_strat" entirely when the scope has only one
        # admissible value (admin/unscoped), otherwise the perturbation
        # is a no-op and effectively wastes an iteration.
        choices: list[str] = [
            "max_cols",
            "lane",
            "padding_mult",
            "astar_cell",
            "astar_bend",  # F-17
            "routing",
            "pack_density",  # C3
        ]
        if len(canvas_choices) > 1:
            choices.append("canvas_strat")
        choice = rng.choice(choices)
        if choice == "max_cols":
            new_cols = max(1, params.max_columns + rng.choice((-1, 1)))
            params = _LayoutParams(
                max_columns=new_cols,
                lane_strategy=params.lane_strategy,
                canvas_strategy=params.canvas_strategy,
                padding_multiplier=params.padding_multiplier,
                astar_cell_size_ratio=params.astar_cell_size_ratio,
                astar_bend_penalty=params.astar_bend_penalty,
                container_pack_density=params.container_pack_density,
            )
        elif choice == "lane":
            new_lane: LaneStrategy = "reserved" if params.lane_strategy == "dense" else "dense"
            if not _pair_is_valid(new_lane, routing):
                # switching lane_strategy produces an invalid pair; fall back to
                # the safe direction (reserved is always valid with any routing)
                new_lane = "reserved"
            params = _LayoutParams(
                max_columns=params.max_columns,
                lane_strategy=new_lane,
                canvas_strategy=params.canvas_strategy,
                padding_multiplier=params.padding_multiplier,
                astar_cell_size_ratio=params.astar_cell_size_ratio,
                astar_bend_penalty=params.astar_bend_penalty,
                container_pack_density=params.container_pack_density,
            )
        elif choice == "routing":
            # Cycle to the next routing strategy in ``_ROUTING_NAMES``. With
            # four entries (gap_fill, lane_track, astar, hybrid), repeated
            # routing perturbations walk the full menu — every strategy
            # reachable from every starting point. Cycle (vs. +/-1 walk)
            # avoids the ladder being absorbing at the endpoints.
            new_routing = _next_in_cycle(_ROUTING_NAMES, routing)
            if not _pair_is_valid(params.lane_strategy, new_routing):
                # skip the invalid routing mutation; keep current routing unchanged
                pass
            else:
                routing = new_routing
        elif choice == "padding_mult":
            new_padding = _next_in_cycle(_PADDING_MULTIPLIER_CHOICES, params.padding_multiplier)
            params = _LayoutParams(
                max_columns=params.max_columns,
                lane_strategy=params.lane_strategy,
                canvas_strategy=params.canvas_strategy,
                padding_multiplier=new_padding,
                astar_cell_size_ratio=params.astar_cell_size_ratio,
                astar_bend_penalty=params.astar_bend_penalty,
                container_pack_density=params.container_pack_density,
            )
        elif choice == "astar_cell":
            new_cell = _next_in_cycle(_ASTAR_CELL_SIZE_CHOICES, params.astar_cell_size_ratio)
            params = _LayoutParams(
                max_columns=params.max_columns,
                lane_strategy=params.lane_strategy,
                canvas_strategy=params.canvas_strategy,
                padding_multiplier=params.padding_multiplier,
                astar_cell_size_ratio=new_cell,
                astar_bend_penalty=params.astar_bend_penalty,
                container_pack_density=params.container_pack_density,
            )
        elif choice == "astar_bend":
            new_bend = _next_in_cycle(_ASTAR_BEND_PENALTY_CHOICES, params.astar_bend_penalty)
            params = _LayoutParams(
                max_columns=params.max_columns,
                lane_strategy=params.lane_strategy,
                canvas_strategy=params.canvas_strategy,
                padding_multiplier=params.padding_multiplier,
                astar_cell_size_ratio=params.astar_cell_size_ratio,
                astar_bend_penalty=new_bend,
                container_pack_density=params.container_pack_density,
            )
        elif choice == "canvas_strat":
            new_canvas: CanvasStrategy = _next_in_cycle(canvas_choices, params.canvas_strategy)
            params = _LayoutParams(
                max_columns=params.max_columns,
                lane_strategy=params.lane_strategy,
                canvas_strategy=new_canvas,
                padding_multiplier=params.padding_multiplier,
                astar_cell_size_ratio=params.astar_cell_size_ratio,
                astar_bend_penalty=params.astar_bend_penalty,
                container_pack_density=params.container_pack_density,
            )
        elif choice == "pack_density":
            # C3: cycle through {0.4, 0.6, 0.8, 1.0} one step at a time.
            new_density = _next_in_cycle(_PACK_DENSITY_CHOICES, params.container_pack_density)
            params = _LayoutParams(
                max_columns=params.max_columns,
                lane_strategy=params.lane_strategy,
                canvas_strategy=params.canvas_strategy,
                padding_multiplier=params.padding_multiplier,
                astar_cell_size_ratio=params.astar_cell_size_ratio,
                astar_bend_penalty=params.astar_bend_penalty,
                container_pack_density=new_density,
            )
        return params, routing


def _next_in_cycle(choices: tuple[_CycleT, ...], current: _CycleT) -> _CycleT:
    """Return the next element in ``choices`` after ``current`` (wrapping)."""
    if current in choices:
        idx = choices.index(current)
        return choices[(idx + 1) % len(choices)]
    return choices[0]
