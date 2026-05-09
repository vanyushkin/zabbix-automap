"""SmartSearchStrategy -- warm-started simulated-annealing-lite over the
discrete (max_columns, lane_strategy, routing) parameter space.

Guarantees: warm-start from StagedSearchStrategy means smart.score <=
staged.score for the same input. Perturbation moves one parameter by +/-1
step at a time; acceptance is greedy with a small Boltzmann tail.
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field

from zabbix_automap.contracts import (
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
    LaneStrategy,
    StagedSearchStrategy,
    _build_result,
    _LayoutParams,
    _params_from_tuple,
    _SearchContext,
)

_ROUTING_NAMES: tuple[str, ...] = ("gap_fill", "lane_track", "astar")
_PLATEAU_LIMIT = 5


@dataclass
class SmartSearchStrategy:
    """Warm-started simulated-annealing-lite layout search."""

    name: str = "smart"
    rng: random.Random = field(default_factory=random.Random)
    initial_temperature: float = 1000.0
    cooling: float = 0.85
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
        # Warm-start from staged: guarantees smart.score <= staged.score.
        staged = StagedSearchStrategy(use_cache=self.use_cache).search(
            tree,
            scope=scope,
            capabilities=capabilities,
            canvas=canvas,
            scorer=scorer,
            budget=budget,
        )
        history: list[IterationCandidate] = list(staged.history)
        best = staged.winner
        if best.score <= budget.early_exit_score:
            return _build_result(history, stopped="early_exit")
        if len(history) >= budget.max_iterations:
            return _build_result(history, stopped="budget")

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
        ctx.history = history
        ctx.best_score = best.score

        temperature = self.initial_temperature
        no_accept_streak = 0
        stop_reason: StoppedReason | None = None
        while len(ctx.history) < budget.max_iterations:
            if no_accept_streak >= _PLATEAU_LIMIT:
                stop_reason = "plateau"
                break
            if ctx.should_stop():
                stop_reason = ctx.stop_reason
                break
            params, routing_name = self._perturb(best)
            cand = ctx.evaluate(params=params, routing_name=routing_name)
            delta = cand.score - best.score
            accept = delta < 0 or self.rng.random() < math.exp(-delta / max(temperature, 1.0))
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

    def _perturb(self, current: IterationCandidate) -> tuple[_LayoutParams, str]:
        params = _params_from_tuple(current.layout_params)
        routing = current.routing_strategy
        choice = self.rng.choice(("max_cols", "lane", "routing"))
        if choice == "max_cols":
            new_cols = max(1, params.max_columns + self.rng.choice((-1, 1)))
            params = _LayoutParams(
                max_columns=new_cols,
                lane_strategy=params.lane_strategy,
                canvas_strategy=params.canvas_strategy,
            )
        elif choice == "lane":
            new_lane: LaneStrategy = "reserved" if params.lane_strategy == "dense" else "dense"
            params = _LayoutParams(
                max_columns=params.max_columns,
                lane_strategy=new_lane,
                canvas_strategy=params.canvas_strategy,
            )
        else:
            idx = _ROUTING_NAMES.index(routing) if routing in _ROUTING_NAMES else 0
            new_idx = max(
                0,
                min(len(_ROUTING_NAMES) - 1, idx + self.rng.choice((-1, 1))),
            )
            routing = _ROUTING_NAMES[new_idx]
        return params, routing
