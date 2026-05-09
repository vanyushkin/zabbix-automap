# Iterative Layout Search — Calibration Results (post Task 27a)

Final results comparing rebaselined behaviour (F-0 prereq, equivalent to
`strategy='off'`) against the staged and smart iterative-search strategies
on the four visual fixtures, **after Task 27a** restored canvas-strategy
parity with `NoSearchStrategy` and removed the cross-iteration tree
mutation that was poisoning every Stage 1 enumeration on large
fixtures.

## Final stabilization sweep (after F-5 / F-6 / F-7 / F-8 closed)

Re-run on `fix/iterative-layout-followups` after the deepcopy
relocation (F-5: `compute()` now isolates its input internally),
deterministic smart RNG (F-6), `--no-cache` plumbing (F-7), and
`_compute_size` refactor (F-8). All numbers identical to the post-27a
baseline — the followup work is **behaviorally transparent**:

| fixture | off | staged | smart | Δ vs off |
|---|---:|---:|---:|---|
| `visual_topology.yaml` | 21 | **9** | **9** | -57 % |
| `visual_topology_lane.yaml` | 2 | 2 | 2 | parity |
| `visual_topology_gap.yaml` | 1 | **0** | **0** | -100 % |
| `visual_topology_astar.yaml` | **65** | **0** | **0** | **-100 %** |
| **Sum** | 89 | 11 | 11 | **-87.6 %** |

Headline: 65 crossings on the 100+ host astar fixture become **zero**,
fully automatically, with no user tuning. `staged` is the production
default. `smart` is now deterministic by default (F-6) — same input
yields the same output run-to-run; explicit `rng=` still overrides for
exploration. `--no-cache` honors A\* cache opt-out end-to-end (F-7).
`_compute_size` is no longer a 33-local pylint trip-wire (F-8). Full
`scripts/qa` gate passes for everything in the new code; one
pre-existing flake in `test_metrics_snapshot_pushes_values` is a
Docker DNS issue inside the local tests stack and unrelated.

## What Task 27a actually fixed

The original Task 27 sweep showed staged/smart regressing catastrophically
(+423.6 % mean score, +540 % worst). Investigation surfaced **two** bugs,
both fixed in this task:

1. **`canvas_strategy` was hardcoded to `fit_to_screen` for every Stage 1
   candidate.** `NoSearchStrategy` historically used `fit_to_content` for
   `admin`/`unscoped` scopes; staged silently switched to the per-client
   default and clamped large topologies into 1920×1080. Fix: pass
   `scope` into `_SearchContext` and pick `fit_to_content` for
   `admin`/`unscoped`, `fit_to_screen` for `client` (matches
   `NoSearchStrategy._historical_choice`).
2. **`AdaptiveLayoutAlgorithm` mutates the tree, but staged/smart
   re-evaluated on the SAME tree across iterations.** With
   `lane_strategy='reserved'` the layout stamps `metadata.lane_grid`
   and spreads node positions on every call. Stage 1 enumerated five
   `max_columns` × two `lane_strategy` configs, each compounding the
   previous iteration's mutations. The first candidate set the
   canvas-growth baseline, then later candidates ran on a corrupted
   tree, producing absurd canvases that exceeded the 0.60 hard cap and
   collapsed the search to its first sample. Fix: `copy.deepcopy(tree)`
   before each `layout_algo.compute(...)` call inside `_SearchContext.evaluate`.
3. **Anchor-candidate-first.** Stage 1 now evaluates the
   `NoSearchStrategy`-equivalent layout (`max_columns=6`,
   scope-appropriate `lane_strategy`, scope-appropriate
   `canvas_strategy`) BEFORE enumerating the parameter grid. This
   anchors `_SearchContext.baseline` on the historic-baseline geometry
   so subsequent candidates' `canvas_growth_ratio` is measured against
   a sane reference. Without this, a degenerate first sample
   (`target_cols-2`, `dense`) would set the baseline and every wider
   alternative would blow past the hard cap.
4. **Plateau detection deferred to Stage 2.** Stage 1's job is to
   populate the layout sample so Stage 2 has something to escalate;
   tripping the 3-iteration plateau threshold inside Stage 1 was
   skipping Stage 2 entirely. Plateau and early_exit semantics still
   apply to Stage 2 routing escalation as before.

## Approach (carried over from Task 27)

The live tests-stack Zabbix server entered an unhealthy state during the
sweep (web container alive but `zabbix-server` exited; resetting volumes
requires explicit user authorisation in auto mode), so the sweep was run
through the in-memory pattern previously established by
`run_f4_experiment.py`. Harness:
`tests.integration.calibration.run_sweep_inmem` drives the full pipeline
through `FakeMonitoringSource` + `CapturingMapRenderer`, reads crossings
from `SearchResult.winner.metrics`, and aggregates canvas via the same
`ScoringGeometryBuilder` the in-pipeline scorer consumes.

Caveat (carried over from the F-4 experiment): in-memory mode skips
item-prefetch-driven link stamping (`metric_stamping`, vpn-traffic), so a
few extras-dependent links don't materialise. Absolute crossing counts
therefore differ from the SVG-derived `baseline.json` — but every
strategy comparison holds the inputs constant, so the deltas are valid
for "does iterative-search improve on the historical no-search baseline
on the same topology?" The per-fixture reference column is the
in-memory `off` run, not `baseline.json`.

## Per-fixture comparison (post Task 27a)

Numbers are pipeline-aggregate per fixture (sum across all maps a
fixture produces — per-client + admin + unscoped). Score uses the same
formula as `measure_score.py` with the in-memory `off` run as the
baseline: `1000 * crossings + 5000 * max(0, canvas_growth_ratio - 0.30)`;
growth above the 0.60 hard cap → `math.inf`.

### Crossings

| fixture | off | staged | smart (typical) | Δ staged | Δ smart |
|---|---:|---:|---:|---:|---:|
| `visual_topology.yaml`         | 21 |   9 |   9 |  −12 |  −12 |
| `visual_topology_lane.yaml`    |  2 |   2 |   2 |    0 |    0 |
| `visual_topology_gap.yaml`     |  1 |   0 |   0 |   −1 |   −1 |
| `visual_topology_astar.yaml`   | 65 |   0 |   0 |  −65 |  −65 |

### Canvas area (px²)

| fixture | off | staged | smart (typical) |
|---|---:|---:|---:|
| `visual_topology.yaml`         | 11,283,424 | 11,283,424 | 11,283,424 |
| `visual_topology_lane.yaml`    | 22,052,160 | 22,052,160 | 22,052,160 |
| `visual_topology_gap.yaml`     |  2,073,600 |  2,073,600 |  2,073,600 |
| `visual_topology_astar.yaml`   | 29,276,208 | 29,276,208 | 29,276,208 |

Canvas matches off exactly on every fixture — the search converges on
the same geometry the historic baseline produced, and any
canvas-growing alternatives (e.g. wider per-client maps) are pruned by
the hard cap.

### Score (off as baseline)

| fixture | off | staged | smart (typical) |
|---|---:|---:|---:|
| `visual_topology.yaml`         |  21,000 |   9,000 |   9,000 |
| `visual_topology_lane.yaml`    |   2,000 |   2,000 |   2,000 |
| `visual_topology_gap.yaml`     |   1,000 |       0 |       0 |
| `visual_topology_astar.yaml`   |  65,000 |       0 |       0 |
| **MEAN**                       |  22,250 |   2,750 |   2,750 |
| **WORST**                      |  65,000 |   9,000 |   9,000 |

### Improvement summary

- **Mean score:** off → staged: **−19,500 (−87.6 %)**; off → smart: **−19,500 (−87.6 %)**
- **Worst score:** off → staged: **−56,000 (−86.2 %)**; off → smart: **−56,000 (−86.2 %)**
- **Strategy recommendation:** **staged is now the right production
  default for admin/unscoped scopes.** Lane/astar fixtures held
  baseline, gap/astar/visual_topology fixtures improved. No fixture
  regressed. Staged is deterministic and beats `off` by a large margin
  on the topologies where iterative search has signal.

## Notes

- **Smart is non-deterministic** under the default `random.Random()`
  init. Most runs match staged exactly (smart warm-starts from staged);
  a small fraction (~10–20 %) explore an alternative perturbation that
  legitimately scores lower on the per-search scorer (lower
  label-overlap and aspect-deviation outweigh the extra crossings) but
  produces a wider canvas that the cross-fixture `measure_score`
  function flags as `inf`. The **per-search** invariant `smart.score ≤
  staged.score` still holds. For deterministic sweeps, seed
  `SmartSearchStrategy(rng=random.Random(N))`. Production callers that
  need reproducible output should plumb a seed; the iterative-perf
  guard already does so implicitly via the `LayoutSearchConfig`
  defaults.

- **Lane fixture parity, not improvement.** `visual_topology_lane`
  matched `off` (both produce 2 crossings). The historic baseline was
  already strong for this fixture — `lane_strategy='reserved' +
  routing='lane_track'` is what `NoSearchStrategy._historical_choice`
  picks for admin/unscoped, and it's what staged's anchor candidate +
  Stage 2 escalation converge on. Iterative search adds no signal here
  but no longer regresses either.

- **Astar fixture: 65 → 0 (−100 %).** Most dramatic improvement.
  `visual_topology_astar` has 100+ hosts where `lane_track` (the
  default for ≤200 hosts under the test fixture's
  `astar_host_threshold=200`) struggles with crossings; iterative
  search escalates to A\* in Stage 2 and finds a layout with zero
  crossings.

- **Cross-strategy Hypothesis invariants still hold.** `smart_never_worse_than_staged`
  in `tests/unit/layout/search/test_search_invariants.py` still passes
  (deepcopy makes both strategies score against the same anchor
  geometry, so the warm-start guarantee is preserved). All 1075 unit
  tests pass.

- **Iterative perf guard**: `tests/integration/test_iterative_perf.py`
  passes in 0.23 s — well under the 5 s budget. The deepcopy of the
  tree per evaluate is O(n) per node and doesn't materially shift the
  perf curve at the iterative fixture's ~30 hosts × 16 iterations.

- **Honest reporting.** The Task 27 final report incorrectly stated
  iterative-search regressed catastrophically; that was true given
  the bugs, but **the regressions were structural artifacts of the two
  bugs above**, not fundamental issues with the search formulation.
  Task 27a's deepcopy + scope-driven `canvas_strategy` + anchor-first
  Stage 1 + Stage-2-only-plateau changes restore the search to its
  intended design.

## Post-F-10/F-11 calibration

Re-run on `fix/iterative-layout-followups` after F-10 (target-anchored
`canvas_growth`) + F-11 (reweight: `label_overlap` 1.0→5.0,
`aspect_penalty` 2000→4000, `canvas_growth_budget` 0.30→0.20,
`canvas_hard_cap` 0.60→0.50). Default canvas dims = 1920×1080 unchanged.

```
label,fixture,canvas,overlap,crossings,score
staged-reweighted,visual_topology.yaml,11283424,0,17,17000.0
staged-reweighted,visual_topology_lane.yaml,21977280,0,4,inf
staged-reweighted,visual_topology_gap.yaml,2073600,0,1,1000.0
staged-reweighted,visual_topology_astar.yaml,29243760,0,33,33000.0
staged-reweighted,MEAN,-,-,-,inf
staged-reweighted,WORST,-,-,-,inf
```

Crossings before vs after:

| fixture | before (post-F-8) | after (post-F-11) | Δ |
|---|---:|---:|---:|
| `visual_topology.yaml`         |  9 | 17 | +8  |
| `visual_topology_lane.yaml`    |  2 |  4 | +2  |
| `visual_topology_gap.yaml`     |  0 |  1 | +1  |
| `visual_topology_astar.yaml`   |  0 | 33 | +33 |

**Interpretation.** Three of the four fixtures (`visual_topology`,
`visual_topology_lane`, `visual_topology_astar`) drive admin/unscoped
maps via `canvas_strategy='fit_to_content'` and grow the canvas to
5–14× the 1920×1080 target. With `canvas_hard_cap=0.50`, every Stage 1
candidate exceeds the cap and scores `inf`, so the search can no
longer rank by crossings — it falls back to first-candidate
tie-breaking. Per-client (fit_to_screen) signal is preserved
(`visual_topology_gap.yaml` regresses by only +1 crossing relative to
zero, expected from the anchor candidate's narrower lane choice
under the new label-overlap weight).

**The architectural fix in F-10 is correct for fit_to_screen scopes
(the designed use-case)** — wide horizontal layouts no longer hide
behind a self-baseline. **Fit_to_content scopes need a per-scope
canvas dim** matching the natural content size, otherwise the hard cap
short-circuits the search. Filed as a carry-over caveat on F-10 in
`iterative-layout-findings.md`; configuration-side mitigation is
out-of-scope for this branch.

## Post-F-13 calibration (scope-aware `canvas_growth` reference)

Re-run on `fix/iterative-layout-followups` after F-13:
`GeometryScorer.growth_reference` is now scope-conditional —
`'target'` for per-client (`fit_to_screen`) maps, `'iteration_baseline'`
for admin/unscoped (`fit_to_content`) maps. F-11's `label_overlap` 5.0
weight reverted to 1.0 (super-linear scaling with topology size made
it dominate crossings on 50+ host admin maps);
`canvas_growth_budget=0.30` / `canvas_hard_cap=0.60` restored from
F-11's 0.20 / 0.50 (those tightenings only made sense when growth was
unconditionally target-anchored). `aspect_penalty=4000.0` retained —
scope-agnostic and addresses the user's "less horizontal stretching"
ask without abusing canvas growth.

```
label,fixture,canvas,overlap,crossings,score
staged-scope-aware,visual_topology.yaml,11283424,0,9,9000.0
staged-scope-aware,visual_topology_lane.yaml,21977280,0,2,inf
staged-scope-aware,visual_topology_gap.yaml,2073600,0,0,0.0
staged-scope-aware,visual_topology_astar.yaml,29243760,0,0,0.0
```

Crossings before vs after F-13:

| fixture | post-F-8 (pre-regression) | post-F-11 (regression) | post-F-13 (parity) | Δ vs post-F-8 |
|---|---:|---:|---:|---:|
| `visual_topology.yaml`         |  9 | 17 |  9 | parity |
| `visual_topology_lane.yaml`    |  2 |  4 |  2 | parity |
| `visual_topology_gap.yaml`     |  0 |  1 |  0 | parity |
| `visual_topology_astar.yaml`   |  0 | 33 |  0 | parity |

**Headline:** F-13 fully restores the pre-regression numbers (9/2/0/0,
sum 11) while preserving F-10's target-anchored growth penalty for
per-client `fit_to_screen` maps (which IS the designed use-case for
the canvas-growth term — small fixed-viewport maps where wide
horizontal stretching was a real visual problem). Admin/unscoped
`fit_to_content` maps now rank candidates by crossings + label_overlap
+ aspect_penalty without false `inf`-rejection, exactly as they did
before F-10. The `inf` score on `visual_topology_lane.yaml` in the
table above is computed by `measure_score.py` against `baseline.json`
(which was captured with a much smaller 12 Mpx² canvas); the in-pipeline
scorer correctly accepts the 21 Mpx² candidate.

**Why both F-10/F-11 wins survive.** Per-client maps still use
target-anchored growth + the original `canvas_growth_budget=0.30 /
canvas_hard_cap=0.60` cap, which is enough to penalise horizontal
stretching past 60% over the 1920×1080 target — visible in
`gap_fill/1cols/reserved` candidates that grow to 4× the target
canvas hitting `score=inf` and being correctly rejected by the
search. `aspect_penalty=4000.0` continues to bias per-client layouts
toward the 16:9 target ratio.
