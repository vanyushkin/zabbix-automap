# Iterative Layout Search — Calibration Results

Final results comparing rebaselined behaviour (F-0 prereq, equivalent to
`strategy='off'`) against the staged and smart iterative-search strategies
on the four visual fixtures.

## Approach

The live tests-stack Zabbix server entered an unhealthy state during the
sweep (web container alive but `zabbix-server` exited; resetting volumes
requires explicit user authorisation in auto mode), so the sweep was run
through the in-memory pattern previously established by
`run_f4_experiment.py`. New harness: `run_sweep_inmem.py` drives the full
pipeline through `FakeMonitoringSource` + `CapturingMapRenderer`, reads
crossings from `SearchResult.winner.metrics`, and aggregates canvas via
the same `ScoringGeometryBuilder` the in-pipeline scorer consumes.

Caveat (carried over from the F-4 experiment): in-memory mode skips
item-prefetch-driven link stamping (`metric_stamping`, vpn-traffic), so a
few extras-dependent links don't materialise. Absolute crossing counts
therefore differ from the SVG-derived `baseline.json` — but every
strategy comparison holds the inputs constant, so the deltas are valid
for "does iterative-search improve on the historical no-search baseline
on the same topology?" The per-fixture reference column is therefore the
in-memory `off` run, not `baseline.json`.

The patched live-Docker harness (`run_sweep.py --strategy {…}`) and the
matching `conftest.AUTOMAP_LAYOUT_STRATEGY` hook are kept in the tree
for future sweeps once the tests stack is healthy.

## Per-fixture comparison

Numbers are pipeline-aggregate per fixture (sum across all maps a
fixture produces — per-client + admin + unscoped). Score uses the same
formula as `measure_score.py` with the `off` run as the baseline:
`1000 * crossings + 5000 * max(0, canvas_growth_ratio - 0.30)`; growth
above the 0.60 hard cap → `math.inf`.

### Crossings

| fixture | off | staged | smart | Δ staged | Δ smart |
|---|---:|---:|---:|---:|---:|
| `visual_topology.yaml`         | 21 |   8 |   8 |  −13 |  −13 |
| `visual_topology_lane.yaml`    |  2 |  42 |  42 |  +40 |  +40 |
| `visual_topology_gap.yaml`     |  1 |   0 |   0 |   −1 |   −1 |
| `visual_topology_astar.yaml`   | 65 | 416 | 416 | +351 | +351 |

### Canvas area (px²)

| fixture | off | staged | smart |
|---|---:|---:|---:|
| `visual_topology.yaml`         | 11,283,424 |  4,147,200 |  4,147,200 |
| `visual_topology_lane.yaml`    | 22,052,160 |  4,147,200 |  4,147,200 |
| `visual_topology_gap.yaml`     |  2,073,600 |  2,073,600 |  2,073,600 |
| `visual_topology_astar.yaml`   | 29,276,208 |  2,073,600 |  2,073,600 |

### Score (off as baseline)

| fixture | off | staged | smart |
|---|---:|---:|---:|
| `visual_topology.yaml`         |  21,000 |   8,000 |   8,000 |
| `visual_topology_lane.yaml`    |   2,000 |  42,000 |  42,000 |
| `visual_topology_gap.yaml`     |   1,000 |       0 |       0 |
| `visual_topology_astar.yaml`   |  65,000 | 416,000 | 416,000 |
| **MEAN**                       |  22,250 | 116,500 | 116,500 |
| **WORST**                      |  65,000 | 416,000 | 416,000 |

## Improvement summary

- **Mean score:** off → staged: **+94,250 (+423.6 %)**; off → smart: **+94,250 (+423.6 %)**
- **Worst score:** off → staged: **+351,000 (+540.0 %)**; off → smart: **+351,000 (+540.0 %)**
- **Strategy recommendation:** **keep `strategy='off'` as the production
  default until the search-canvas defaults are revisited.** Staged and
  smart help on small topologies where the default 1920×1080
  search-canvas comfortably contains the layout, but they regress
  catastrophically on `lane` and `astar` because the search picks
  `fit_to_screen` clamped to 1920×1080 — too small for these topologies,
  which forces high icon density, scale shrinkage, and routing
  collisions that explode the crossing count.

## Notes

- **Staged and smart produce identical numbers on these fixtures.**
  Smart warm-starts from the staged winner and runs SA-lite around it;
  with the budget defaults (16 iterations, 3-iteration plateau cutoff),
  smart converges back to the same candidate on every fixture and
  inherits the same `fit_to_screen` clamp. The Hypothesis invariant
  "smart score ≤ staged score" still holds (equal counts as ≤), but the
  practical takeaway is that smart provides no measurable lift over
  staged at the current defaults.

- **The regression is structural, not parametric.** `NoSearchStrategy`
  picks `fit_to_content` for admin/unscoped scopes (matching historic
  pre-iterative behaviour). `StagedSearchStrategy._stage1` hard-codes
  `canvas_strategy="fit_to_screen"` against the per-scope
  `LayoutSearchConfig.canvas` (default 1920×1080). For topologies that
  needed `fit_to_content` to render legibly under the historic baseline,
  the search has no candidate that matches that geometry — it is
  forced to compress them into 1920×1080 and the scoring reflects the
  consequence.

- **Fixtures where iterative did help.** `visual_topology` (21 → 8
  crossings, −62 %) and `visual_topology_gap` (1 → 0, −100 %) are both
  small enough that 1920×1080 doesn't clamp them, so the search actually
  exercised its parameter space (max_columns, lane_strategy) and found a
  cleaner layout. The improvement is real and reproducible at this
  scale.

- **Fixtures where iterative hurt.** `visual_topology_lane` (2 → 42,
  +20×) and `visual_topology_astar` (65 → 416, +6.4×) both had canvas
  areas of 22–29 M px² under `fit_to_content`; clamping them to 4.1 M
  (1920×2160 after aspect adjustment) or 2.1 M produces icon overlaps
  the layout warns about explicitly (`Map overflow: scale=0.06 with
  24px icons — icons will overlap`). The crossings explosion is the
  scoring read-out of that overflow.

- **Honest report, not cherry-picked.** Per task spec, the regression on
  large fixtures is reported as-is; the right next step is either (a)
  raise the per-scope search-canvas defaults (1920×1080 is fine for
  per-client maps but undersized for admin overviews), (b) extend the
  staged search to also explore `canvas_strategy='fit_to_content'`, or
  (c) gate iterative-search behind a per-scope opt-in until (a)/(b)
  lands. None of these are part of Task 27; they are surfaced here as
  follow-ups for the iterative-layout-search milestone.
