# Iterative Layout Search — Design

**Date:** 2026-05-09
**Author:** brainstorming session (vladislav + Claude)
**Status:** Draft, awaiting user review

## Problem

Current `Pipeline.run()` picks a single `(AdaptiveLayoutAlgorithm, EdgeRouter)`
configuration per scope (client / admin / unscoped) and renders once. The
configuration is heuristic — `max_columns=6`, `lane_strategy` per scope,
routing strategy per scope with one threshold-based escalation. Two
consequences:

1. **Canvas / container sizing happens without full label awareness.** Container
   header labels (city / client names) and waypoint metric labels (link speed
   labels) do not enter container-size or canvas-size calculations. The
   pipeline picks a configuration "almost blind" with respect to the labels
   that will sit on top.

2. **No quality-driven feedback.** If the chosen configuration produces a
   stretched 6-cities-in-1-row layout, or many crossings, the pipeline
   commits that result. Visible-quality criteria — link crossings, label
   overlap, aspect ratio, canvas growth — are measured offline by
   `tests/integration/calibration/measure_score.py` but never feed back
   into render-time decisions.

The user's stated goal: turn map generation into an iterative quality-driven
process so every map gets near-optimal layout. Time budget is generous —
maps regenerate hourly / daily, so seconds-vs-minutes is uncritical; the
priority is automated discovery of the best visualisation.

## Scope

This spec covers:

- A geometry-based **GeometryScorer** that evaluates a `LayoutResult` on four
  dimensions: link crossings, label overlap (icon/label/link), aspect-ratio
  deviation from a configurable target, canvas growth from a baseline.
- A **`LayoutSearchStrategy` Protocol** with three implementations:
  `staged` (default), `smart` (opt-in deeper search), `off` (single-shot,
  backward-compatible).
- A **`CanvasTarget` config** that drives both target aspect ratio and
  available canvas dimensions parametrically.
- **Multi-variant maps**: same scope can render to multiple canvas targets
  (office monitor, ultrawide, wall display), each with its own search.
- **Pipeline integration** that wires the search loop between topology-build
  and renderer, exactly one renderer call per (scope × variant) winner.
- **Findings log discipline**: every shortcoming surfaced by the search must
  carry an empirical reproducer before being fixed.

Explicitly out of scope:

- Replacing `AdaptiveLayoutAlgorithm` itself (it remains; only its
  parameters become search variables).
- Online use of Playwright at production render time (visual tests remain
  the gold-standard verification path; they are not in the request loop).
- Bayesian optimisation infrastructure (rejected during brainstorming as
  overkill for the search-space size).

## Architecture

```
YAML config
    │
    ▼
ZabbixMonitoringSource → MetadataEnricher → ClientScope → TopologyEngine
    │
    ▼
┌────────────────────────────────────────────────────────────────┐
│  for each (scope, variant) in render_targets:                  │
│      search_config = resolve_search_config(scope, variant)     │
│      search_strategy = SEARCHES[search_config.strategy]        │
│      result = search_strategy.search(                          │
│          tree, scope=scope, capabilities=caps,                 │
│          scorer=GeometryScorer(config=search_config),          │
│          budget=search_config.budget,                          │
│      )                                                         │
│      winner = result.winner                                    │
│      plan = policy.build_plan(winner.layout, map_name=...)     │
│      rendered = renderer.render(plan)                          │
└────────────────────────────────────────────────────────────────┘
```

Renderer is invoked once per winner — search runs entirely in-memory.

### Module layout

```
src/zabbix_automap/layout/
    adaptive.py            # unchanged behaviour; receives search-driven params
    base.py                # LayoutAlgorithm Protocol (unchanged)
    scoring.py             # NEW: GeometryScorer, ScoringGeometry, ScoreWeights
    scoring_builder.py     # NEW: LayoutResult → ScoringGeometry, label rect derivation
    search/
        __init__.py        # SEARCHES registry
        base.py            # LayoutSearchStrategy Protocol
        staged.py          # StagedSearchStrategy
        smart.py           # SmartSearchStrategy (warm-start from staged)
        no_search.py       # NoSearchStrategy (backward-compat)
        budget.py          # SearchBudget dataclass
        contracts.py       # IterationCandidate, SearchResult

src/zabbix_automap/config/
    output.py              # extended: layout_search, per_scope_layout_search, variants
```

### Contracts

```python
@dataclass(frozen=True)
class LabelBox:
    rect: Geometry
    kind: Literal["host_label", "container_label", "link_label", "waypoint_metric"]
    owner_id: str

@dataclass(frozen=True)
class ScoringGeometry:
    icon_rects: list[Geometry]
    label_rects: list[LabelBox]
    polylines: list[list[tuple[int, int]]]
    canvas_width: int
    canvas_height: int

    @property
    def area(self) -> int:
        return self.canvas_width * self.canvas_height

@dataclass(frozen=True)
class ScoreWeights:
    crossings: float = 1000.0
    label_overlap: float = 1.0           # per pixel² of overlap
    aspect_penalty: float = 2000.0       # per unit deviation above tolerance
    canvas_growth: float = 5000.0        # per unit growth above budget
    canvas_growth_budget: float = 0.30
    canvas_hard_cap: float = 0.60

@dataclass(frozen=True)
class Metrics:
    crossings: int
    label_overlap_px: int
    canvas_aspect: float
    aspect_deviation: float
    canvas_growth_ratio: float

@dataclass(frozen=True)
class CanvasTarget:
    width: int = 1920
    height: int = 1080
    aspect_tolerance: float = 0.3

    @property
    def aspect_ratio(self) -> float:
        return self.width / self.height

@dataclass(frozen=True)
class IterationCandidate:
    layout: LayoutResult
    layout_params: dict[str, object]
    routing_strategy: str
    score: float
    metrics: Metrics

@dataclass(frozen=True)
class SearchBudget:
    max_iterations: int = 16
    early_exit_score: float = 0.0
    plateau_iterations: int = 3
    wall_clock_seconds: float | None = None

@dataclass(frozen=True)
class SearchResult:
    winner: IterationCandidate
    history: tuple[IterationCandidate, ...]
    stopped_reason: Literal["early_exit", "plateau", "budget", "exhausted"]
```

### `LayoutSearchStrategy` Protocol

```python
@runtime_checkable
class LayoutSearchStrategy(Protocol):
    name: str

    def search(
        self,
        tree: TopologyTree,
        *,
        scope: Literal["client", "admin", "unscoped"],
        capabilities: RendererCapabilities,
        canvas: CanvasTarget,
        scorer: GeometryScorer,
        budget: SearchBudget,
    ) -> SearchResult: ...
```

### `StagedSearchStrategy` (default)

```
Stage 1 — Layout enumeration with cheap routing:
    target_cols ≈ ceil(sqrt(n_root_children * canvas.aspect_ratio))
    candidates = [target_cols-2, target_cols-1, target_cols, target_cols+1, target_cols+2]
                  × {dense, reserved} lane_strategy
    For each: route with GapFillStrategy (cheapest), score.
    Keep top-K=3 by score.

Stage 2 — Routing escalation on top-K:
    For each top-K layout: try LaneTrackStrategy, then AStarRoutingStrategy.
    Early-exit if score ≤ early_exit_score (default 0.0).
    Plateau-exit if budget.plateau_iterations consecutive iterations without improvement.

Stage 3 — return min(history, key=lambda c: c.score)
```

Typical evaluations per map: 12-18, all in-memory (sub-second). Deterministic.

### `SmartSearchStrategy`

```
1. Warm-start: best = StagedSearchStrategy().search(...).winner
2. While iterations < budget.max_iterations and not plateau:
   a. neighbour = perturb(best.layout_params)
      — change exactly one parameter by ±1 step (max_cols, padding multiplier,
        lane_strategy, routing_strategy)
   b. candidate = evaluate(neighbour)
   c. if candidate.score < best.score: accept
      else with prob exp(−Δscore/T): accept (T decays)
3. plateau-exit if 5 consecutive iterations no-accept
4. return min(history, key=score)
```

Guarantees `smart_score ≤ staged_score` because of warm-start. Hypothesis
property test enforces this.

### `NoSearchStrategy`

Equivalent to current pipeline behaviour: builds the historically-correct
`(AdaptiveLayoutAlgorithm, EdgeRouter)` for the scope — preserving the
existing per-scope dispatch including the `host_count >
astar_host_threshold` switch from `lane_track` to `astar` for admin/
unscoped — and returns a single-element `SearchResult`. Used for hermetic
unit tests and explicit opt-out.

## GeometryScorer

```python
class GeometryScorer:
    def __init__(self, *, weights: ScoreWeights, canvas: CanvasTarget) -> None: ...

    def score(
        self, sg: ScoringGeometry, baseline: ScoringGeometry,
    ) -> tuple[float, Metrics]:
        # `baseline` is the very first ScoringGeometry the search produced
        # for this map (Stage-1 candidate #0). Subsequent candidates'
        # canvas growth is measured relative to it. Stored on the search
        # strategy and passed in unchanged for every candidate.
        crossings = count_pairwise_crossings(sg.polylines)
        overlap = sum_label_overlap(sg)         # 3 collision types
        ratio = sg.canvas_width / sg.canvas_height
        deviation = max(0.0, abs(ratio - self._canvas.aspect_ratio)
                              - self._canvas.aspect_tolerance)
        growth = (sg.canvas_width * sg.canvas_height) / max(1, baseline.area())
        if growth - 1.0 > self._weights.canvas_hard_cap:
            return math.inf, Metrics(...)
        growth_over_budget = max(0.0, growth - 1.0 - self._weights.canvas_growth_budget)
        score = (
            self._weights.crossings * crossings
            + self._weights.label_overlap * overlap
            + self._weights.aspect_penalty * deviation
            + self._weights.canvas_growth * growth_over_budget
        )
        return score, Metrics(...)
```

### Aspect-ratio penalty band

```
target = canvas.aspect_ratio  (computed from CanvasTarget.width/height)
tolerance = canvas.aspect_tolerance  (default 0.3)
no-penalty zone: target − tolerance ≤ ratio ≤ target + tolerance
```

For a 1920×1080 target (aspect=1.778), the no-penalty zone is
[1.478, 2.078] — natural variation absorbed without penalty, but a 5:1
horizontal stretch gets a substantial penalty (>5×crossing-cost).

For a 3440×1440 ultrawide target (aspect=2.39), the no-penalty zone shifts
upward — wide layouts that would be penalised on 16:9 are accepted on
ultrawide. **No special-case logic for different canvases**: search is
naturally adaptive because `target_aspect` is derived from canvas dims.

### Label overlap (closes F-2)

Computes pixel² of overlap across three collision types:

1. `host_label × link_polyline` — most common Zabbix defect (waypoint
   metric labels falling on icons).
2. `link_label × link_label` — two metric labels on crossing links.
3. `host_label × host_label` — labels merging in dense containers.

`icon × icon` collisions excluded — `AdaptiveLayoutAlgorithm` already
prevents them physically.

`ScoringGeometryBuilder` materialises label rects from `LayoutResult` +
`RenderPolicy` templates using `caps.font_char_px` × len(line) ×
n_lines. Wraps existing logic in `_leaf_cell_width` and the new
container-label sizing introduced by F-1.

## Configuration

```yaml
output:
  per_client_maps: true
  admin_overview: true
  unscoped_map: true

  # Default for all scopes
  layout_search:
    strategy: staged              # staged | smart | off
    max_iterations: 16
    plateau_iterations: 3
    wall_clock_seconds: null
    canvas: { width: 1920, height: 1080, aspect_tolerance: 0.3 }
    weights:
      crossings: 1000.0
      label_overlap: 1.0
      aspect_penalty: 2000.0
      canvas_growth: 5000.0

  # Per-scope override (optional, fields fall back to default)
  per_scope_layout_search:
    admin:
      canvas: { width: 3840, height: 2160 }
      strategy: smart

    client:
      strategy: staged

    unscoped:
      # Multi-variant — generates N maps from one topology
      variants:
        - name: office
          canvas: { width: 1920, height: 1080 }
        - name: ultrawide
          canvas: { width: 3440, height: 1440 }
          strategy: smart
        - name: wall
          canvas: { width: 7680, height: 4320 }
          strategy: smart
          weights:
            crossings: 2000.0
            aspect_penalty: 500.0
```

### Map naming

| Form | Map name |
|---|---|
| single-variant | `{prefix}{scope}` (unchanged) |
| multi-variant | `{prefix}{scope}-{variant}` |

Single-variant case preserves existing names → configs without `variants:`
behave identically. `automap_marker` cleanup convention works as before
because the marker lives in description, not in the name.

### CLI surface

```bash
zabbix-automap map --config config.yaml
zabbix-automap map --config config.yaml \
    --canvas-width 3840 --canvas-height 2160 \
    --search-strategy smart
zabbix-automap map --config config.yaml --explain
```

`--explain` prints search history per map (iteration count, params, score,
metrics, stopped_reason). Emit goes to stdout in human-readable form;
also dumped as JSON sidecar next to render output if
`--explain --explain-json=path.json` flag combo is given.

### Backward compat

Configs without `layout_search` block default to `strategy: staged` with
canvas 1920×1080. They get iterative-search improvement for free.
`strategy: off` restores pre-spec behaviour exactly.

## Pipeline integration

`Pipeline.run()` changes:

1. `_render_targets()` extended to yield `(label, hosts, map_name, scope, search_config)`,
   expanding multi-variant scopes into one entry per variant.
2. `_layout_and_router_for(scope, host_count)` deleted; replaced with
   `_search_for(scope, search_config)` returning `LayoutSearchStrategy`
   instance configured for that variant.
3. `_render_for_subset()` calls `search_strategy.search(tree, ...)` instead
   of separate layout + router calls; routes only the winner.
4. Pre-fetch logic (WAN/LAN/host-traffic items) stays unchanged.

## Testing

### Unit tests (no Docker)

```
tests/unit/layout/scoring/
  test_geometry_scorer.py
  test_aspect_penalty.py
  test_label_overlap.py
  test_scoring_geometry_builder.py
tests/unit/layout/search/
  test_staged_strategy.py
  test_smart_strategy.py
  test_no_search_strategy.py
  test_budget.py
  test_search_invariants.py     # Hypothesis property tests
```

Hypothesis invariants:

- `smart_score ≤ staged_score` (warm-start guarantee)
- `staged` deterministic given equal inputs
- aspect-deviation inside tolerance ⇒ aspect_penalty == 0
- canvas growth above hard-cap ⇒ score == infinity

### Integration tests (visual fixtures)

New fixtures + JSON-sidecar `Metrics` dump:

```
tests/integration/visual_topology_iterative.yaml
tests/integration/visual_topology_ultrawide.yaml
tests/integration/visual_topology_multivariant.yaml
```

Each generates a per-fixture screenshot (post-`9ab3a10` naming, no overwrite)
and a JSON-sidecar with extracted `Metrics`.

**Cross-scorer invariant test**: geometry-scorer and SVG-scorer
(`measure_score.py`) must agree on `crossings` and `canvas_area` for the
same fixture. Disagreement is a bug in one of them and blocks the test
suite.

### Calibration discipline

**F-0 prerequisite**: rebaseline `tests/integration/calibration/baseline.json`
on current code with per-fixture screenshots, BEFORE any iterative-search
code lands. Without rebaseline we cannot distinguish "iterative search
helped" from "fixed the screenshot overwrite bug".

```
Step 1: pytest tests/integration/calibration/run_sweep.py --baseline
        → writes new baseline.json (committed)
Step 2: per F-fix, run_sweep --filter F-N → committed results note
Step 3: full sweep after iterative-search lands → final before/after table
```

### Performance guard

```python
def test_iterative_pipeline_perf_budget(pipeline, fixture):
    start = time.monotonic()
    pipeline.run()
    elapsed = time.monotonic() - start
    assert elapsed < 5.0
```

Sanity guard against accidental quadratic operations, not a hard SLA.

### Coverage

`scripts/qa --cov-fail-under=90` continues to apply; new code must
contribute, not require exception.

## Findings log

`docs/superpowers/notes/iterative-layout-findings.md` is created at start
of implementation and grows through the project. Initial contents:

| ID | Hypothesis | Confidence | Reproducer | Priority | Status |
|---|---|---|---|---|---|
| F-0 | Pre-`9ab3a10` calibration baselines were corrupted by per-fixture screenshot overwrite | High (commit confirms) | Re-run sweep on current code with per-fixture naming | **P0 prereq** | pending |
| F-1 | Container header label not factored into container width | Low (code-reading) | `test_long_container_label_widens_container` (fails on current code) | P0 | pending |
| F-2 | Waypoint metric labels lack bbox in LayoutResult | High (structural fact) | API inspection of LayoutResult | P0 (part of scorer) | pending |
| F-3 | Routing-cache key omits strategy params | Low (from v1.8 notes) | Two-cell-size-ratio script comparing hash + waypoints | P0 | pending |
| F-4 | `outer_lane_width_px` had no effect on crossings | Low (from v1.8 notes, suspect) | Re-run iter 6 v1.8 sweep on rebaselined fixtures | P1 | pending |

Discipline rule: every F-task gets reproducer → fix → verification (TDD).
No "fix" lands without an empirical reproducer that fails before it and
passes after. Findings discovered during implementation are appended in
the same format.

Priority buckets:

- **P0** — blocks scorer correctness or search correctness. Must land
  before iterative-search ships.
- **P1** — improves layout quality but iterative-search ships without it;
  tackled in same effort if reproducer confirms hypothesis.
- **P2** — orthogonal to iterative-search; spun out as a separate followup.

## Risks

1. **Search-space explosion if `lane_strategy` × `padding` × routing × icon_size
   all multiply.** Mitigation: staged strategy enumerates layouts at
   coarse granularity (Stage 1 only); fine-grained variation lives in
   smart strategy and only on warm-start neighbour search.

2. **Geometry-scorer disagrees with rendered SVG.** Possible if label rect
   derivation diverges from what Zabbix actually paints. Mitigation:
   cross-scorer invariant test (6c); Playwright DOM extractor for
   label_overlap ground truth.

3. **Routing cache contamination across iterations** (F-3). Mitigation:
   F-3 is P0 and lands before iterative-search uses any cached output.

4. **Multi-variant doubles renderer cost.** Acceptable: renderer cost is
   linear in maps, and this is by design — user explicitly wants multi-
   variant output. Mitigation: variants opt-in (single-variant remains
   default).

5. **Calibration baseline drift.** Each F-fix changes baseline numbers.
   Mitigation: `run_sweep --baseline` re-records before each F-batch,
   with results committed alongside the fix so history is auditable.

## Open questions for review

- Default `target_aspect_tolerance` set at 0.3 — wide enough to absorb
  natural variation, narrow enough to flag 3:1 stretching. Confirm value.
- Default weights ratio (1000 / 1 / 2000 / 5000) chosen to make
  one crossing ≈ one full unit of aspect deviation ≈ one budget-violation
  unit. Can be re-tuned during calibration sweep.
- Should `--explain` output land in the `PipelineRunReport` returned by
  `Pipeline.run()` (programmatic) or only via CLI flag (printed)?
  Default proposal: both; `PipelineRunReport.search_history` field added.
