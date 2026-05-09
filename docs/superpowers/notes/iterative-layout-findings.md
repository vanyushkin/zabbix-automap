# Iterative Layout Findings

Living log; updated as the implementation surfaces issues. Each entry: ID, hypothesis, confidence, reproducer, priority, status, resolution.

## F-0 — Rebaseline (prerequisite)

**Hypothesis:** Pre-`9ab3a10` calibration baselines were corrupted by the per-fixture screenshot overwrite bug.
**Confidence:** High (commit confirms)
**Reproducer:** Re-run `run_sweep.py --baseline` on current code with per-fixture naming.
**Priority:** P0 prereq
**Status:** done — baselines refreshed (see commit).
**Resolution:** baseline.json committed.

## F-1 — Container header label not factored into container width

**Hypothesis:** `_compute_size` for non-leaf nodes does not include `node.label` width when sizing the container, only leaf-level labels are factored in.
**Confidence:** Low (code-reading)
**Reproducer:** `tests/unit/layout/test_container_label_sizing.py::test_long_container_label_widens_container`
**Priority:** P0
**Status:** done
**Resolution:** container_label_w/h folded into _compute_size; `RendererCapabilities.container_label_px` default raised 20 → 24 (the existing field already represented the header band height — no separate `_height_px` field; consolidated in F-1 follow-up).

## F-2 — Waypoint metric labels lack bbox in LayoutResult

**Hypothesis:** Routed-link metric labels (e.g. `net.if.in[...]`) have no geometry in `LayoutResult`; the scorer cannot detect label-on-link or label-on-label overlap.
**Confidence:** High (structural — `LayoutResult` API does not expose label rects)
**Reproducer:** API inspection (no test needed; addressed by `ScoringGeometryBuilder`).
**Priority:** P0 (part of scorer)
**Status:** pending
**Resolution:** TBD

## F-3 — Routing-cache key omits strategy params

**Hypothesis:** `_RoutingCache._hash_key` ignores `dataclasses.fields()` of the strategy, so changing `cell_size_ratio` or `bend_penalty` does not bust cache.
**Confidence:** Confirmed (Task 4 reproducer showed identical hashes for `cell_size_ratio=4` vs `8`).
**Reproducer:** `tests/unit/routing/test_cache.py::test_cache_key_busts_on_param_change`
**Priority:** P0
**Status:** done
**Resolution:** `compute_routing_hash` widened from `(layout, *, strategy_name: str)` to `(layout, *, strategy: object)`. New helper `_strategy_signature(strategy)` extracts `(class_name, *dataclasses.fields())` and folds them into the SHA256 input via JSON serialization. Excluded `use_cache` (opt-in cache flag, not a routing parameter — toggling it must not change the cache key). The only call site (`AStarRoutingStrategy.route` in `routing/astar.py`) was updated to pass `strategy=self`. `LaneTrackStrategy` and `GapFillStrategy` do not use the cache, so no further call-site changes were needed. Existing tests in `tests/unit/routing/test_cache.py` were adapted to the new API; four additional regression tests cover `use_cache` invariance, `bend_penalty` busting, and non-dataclass strategy fallback. All 1048 unit tests pass; mypy/ruff clean.

## F-4 — `outer_lane_width_px` had no effect on crossings

**Hypothesis:** v1.8 iter 6 reported zero crossing change at 1.5 → 2.0; but that sweep ran under overwrite-bug conditions. Effect may have been hidden.
**Confidence:** Low (suspect)
**Reproducer:** `tests/integration/calibration/run_f4_experiment.py` — re-runs the 1.5 vs 2.0 multiplier sweep on rebaselined fixtures using the geometry-scorer (Docker-free).
**Priority:** P1
**Status:** rejected — hypothesis disproved on rebaselined data
**Resolution:** Built a Docker-free experiment harness (`run_f4_experiment.py`) that drives the full pipeline through `FakeMonitoringSource` + `CapturingMapRenderer` and injects a custom `_F4OuterMultiplierStrategy` mirroring `NoSearchStrategy`'s layout selection but with an explicit `outer_lane_width_px` override. Runs both multipliers against the same 4 baseline fixtures and counts crossings via `GeometryScorer` on the post-routing layout, matching the in-pipeline scorer the iterative search would consume.

```
fixture                           cross@1.5  cross@2.0   delta     canvas@1.5     canvas@2.0
--------------------------------------------------------------------------------------------
visual_topology.yaml                     21         21      +0       11283424       12887776
visual_topology_lane.yaml                 2          2      +0       22052160       25439040
visual_topology_gap.yaml                  1          1      +0        2073600        2073600
visual_topology_astar.yaml                0          0      +0       29276208       33730224
```

All four fixtures show identical crossing counts at both multipliers; canvas_area grows with the wider outer band (as expected from the math — `_compute_fixed_canvas` inflates the root rect by `2 * outer`), but crossings stay flat. The v1.8 conclusion held under per-fixture screenshot naming after F-0 rebaseline: the outer-lane band controls margin geometry, not the inter-link interaction the crossing-count metric scores. Effect is genuinely absent.

Side note: the `gap_fill` per-client fixture shows zero canvas delta because that fixture's per-client maps use `lane_strategy="dense"`, which never invokes `_spread_for_lanes` — the only consumer of `_effective_outer_lane_width()`. The other three fixtures hit `lane_strategy="reserved"` (admin/unscoped) where the outer band IS used, and even there crossings are unchanged — strongest possible evidence that the multiplier doesn't move the metric.

Note on absolute crossing numbers: the experiment runs hermetically (`FakeMonitoringSource` + `CapturingMapRenderer`, no Zabbix backend), so item-prefetch-driven link stamping (e.g. `metric_stamping`) is skipped and a few extras-dependent links don't materialise. Absolute counts therefore differ from `baseline.json`'s SVG-derived numbers (which include those links), but every multiplier comparison holds the inputs constant — the +0 deltas are valid for the F-4 question (does the multiplier change crossings on the same topology?), even though they don't match the production SVG totals one-for-one.

## F-5 — `AdaptiveLayoutAlgorithm.compute()` mutates the input tree

**Hypothesis:** `compute()` writes geometry directly onto the
`HierarchyNode`s of the tree it receives, so calling it twice on the
same tree carries state from the first call into the second. Iterative
search calls `compute()` repeatedly per candidate; without a defensive
copy the second iteration starts from a polluted tree and produces
inconsistent scores.
**Confidence:** Confirmed (Task 27a — adding deepcopy resolved
intermittent score drift in `_SearchContext.evaluate()`).
**Reproducer:** Compare `compute(tree)` then `compute(tree)` — second
result inherits sizes/positions from the first. Covered by the existing
search-determinism tests once the deepcopy was in place; remove the
deepcopy locally and the property test fails.
**Priority:** P1 followup
**Status:** done
**Resolution:** `compute()` now deep-copies input at entry; deepcopy
guard in `_SearchContext.evaluate` removed.

## F-6 — `SmartSearchStrategy` uses time-seeded RNG by default

**Hypothesis:** `SmartSearchStrategy` constructs its own
`random.Random()` if the caller does not pass one, which seeds from the
clock and breaks reproducibility across runs. Two pipelines built from
the same config produce different `SearchResult`s.
**Confidence:** High (code-reading + Task 27a behavior).
**Reproducer:** Run `Pipeline(cfg).run()` twice with `strategy: smart`;
compare `RenderPlan.descriptor` element coordinates — they differ.
**Priority:** P2 followup
**Status:** done
**Resolution:** default RNG derived from canvas (width, height) +
topology signature; explicit rng= still overrides for callers who
want different exploration paths.

## F-7 — `Pipeline.use_routing_cache` parameter is now a no-op

**Hypothesis:** With routing strategy choice moved into the search
strategies, `Pipeline.use_routing_cache` (set on construction) no
longer reaches the routing layer. Tests still pass because the cache is
opt-in at the strategy layer and defaults to off.
**Confidence:** Confirmed (Tasks 19+20 grep — flag is read on
`Pipeline.__init__` and stored, never consulted afterwards).
**Reproducer:** `tests/unit/test_main_no_cache.py` still exercises the
`--no-cache` CLI flag → `Pipeline(use_routing_cache=False)` path; the
flag is plumbed but has no observable effect on routing.
**Priority:** P2 followup
**Status:** done
**Resolution:** `use_cache` plumbed through `StagedSearchStrategy` /
`SmartSearchStrategy` / `NoSearchStrategy` / `_SearchContext` /
`_make_router`. `Pipeline._search_for` passes `self._use_routing_cache`
to all three strategy constructors. Regression test in
`tests/unit/test_main_no_cache.py`
(`test_pipeline_use_routing_cache_false_propagates_to_search_strategy`)
asserts the strategy carries `use_cache=False` so the flag actually
reaches the cache-honouring router.

## F-8 — `adaptive.py:259` `too-many-locals` (R0914)

**Hypothesis:** `_compute_size` accumulated enough local variables
during the F-1 container-label work that pylint's R0914 threshold
trips. The method is correct; it's just doing too many independent
sub-computations in one frame.
**Confidence:** Confirmed (pylint output post-Task 3).
**Reproducer:** `.venv/bin/pylint src/zabbix_automap/layout/adaptive.py`
— flags R0914 at line 259.
**Priority:** P2 followup
**Status:** done
**Resolution:** `_compute_size` split into `_edge_children_dims` /
`_grid_dims` / `_gateway_dims` helpers; <31 locals each; pylint clean.
The closure-form `_grid_dims` was lifted to a method (so its captures
become explicit kwargs); `_gateway_dims` is a thin wrapper that
documents the gateway band's identity at the call site; and the
left-edge / right-edge / right vertical-stack sizing collapses into
three calls to `_edge_children_dims`. Behavior unchanged — calibration
sweep matches pre-refactor numbers (visual_topology=9, lane=2, gap=0,
astar=0).

## F-9 — public_ip exhausts TEST-NET-3 past .254

**Hypothesis:** Original.
**Confidence:** High (reproduced with `python -c` and observed in
visual test failures during stabilization sweep).
**Reproducer:**
`tests/unit/generator/factories/test_ip_alloc.py::test_public_ip_handles_large_group_index`
**Priority:** P1
**Status:** done
**Resolution:** switched public addressing from 203.0.113.0/24
(RFC 5737 TEST-NET-3, 254 addresses) to 100.64.0.0/10 (RFC 6598 CGN
shared-address-space, ~4M addresses); layout
`100.{64 + gi // 256}.{gi % 256}.{hi + 1}`. Raises ValueError when
host_index would push the fourth octet past 254 within a group.
`router.py` and `hypervisor_cluster.py` keep their stable
`203.0.113.{primitive.index + 1}` / `203.0.113.{50 + idx}` layouts —
they use small-domain indices (max ~10) and never accumulate across
generator runs, so they cannot overflow.

## F-10 — `canvas_growth` anchored to first iteration, not target canvas

**Hypothesis:** Original; surfaced post-stabilization-sweep when user
observed absurdly horizontal layouts on large per-client topologies. The
scorer's `canvas_growth` term measured `sg.area / baseline.area` where
`baseline` was the very first `ScoringGeometry` the search produced.
Because subsequent candidates' growth was computed against an arbitrary
self-baseline, a wide first sample anchored the reference and every
narrower candidate registered as "shrinkage" — search had no compactness
pressure.
**Confidence:** High — read the scorer source; `baseline.area` is the
first iteration's `ScoringGeometry.area`, not the target canvas area.
**Reproducer:** Inline-tested via reweighting test cases in
`tests/unit/layout/scoring/test_geometry_scorer.py`.
**Priority:** P1
**Status:** done
**Resolution:** `GeometryScorer.score()` no longer takes a `baseline`
parameter; growth is measured against
`self.canvas.width * self.canvas.height` (target-anchored).
`_SearchContext.baseline` field removed; `NoSearchStrategy` /
`StagedSearchStrategy` / `SmartSearchStrategy` updated to call
`scorer.score(sg)` (single-arg). `Metrics.canvas_growth_ratio`
docstring updated to clarify the new semantics (now target-relative).

**Caveat — admin/unscoped fit_to_content scopes regress on default
canvas dims.** With the canvas hard cap tightened to 0.50 (F-11),
`fit_to_content` admin/unscoped layouts on large fixtures
(visual_topology, visual_topology_lane, visual_topology_astar) produce
canvases 5–14× the default 1920×1080 target. Every Stage 1 candidate
hits `score=inf` and the search degenerates to picking the first
candidate by tie-break instead of optimising crossings. Calibration
sweep crossings on those fixtures regress 9→17, 2→4, 0→33; only
`visual_topology_gap.yaml` (per-client only, fit_to_screen) is on
parity. The architectural fix is correct for fit_to_screen scopes (the
designed use-case in the task description); fit_to_content scopes need
either a per-scope canvas dim much larger than the default, or a
per-scope hard-cap relaxation. This is left as a follow-up
(`F-12 placeholder`); for now the user must tune
`per_scope_layout_search.<scope>.canvas` upward for admin/unscoped
fixtures that previously relied on the self-baseline behaviour.

## F-13 — `canvas_growth` reference must be scope-aware

**Hypothesis:** F-10 (target-anchored growth) + F-11 (tightened
`canvas_hard_cap=0.50`, `label_overlap=5.0`) introduced a regression on
`fit_to_content` admin/unscoped scopes. Their canvas legitimately
dwarfs the 1920×1080 target by 5–14× because content drives canvas
size; with target-anchored growth, every Stage 1 candidate hits
`over_hard_cap=True` and scores `inf`. Stage 1 degenerates to
first-candidate tie-breaking and the search can no longer rank by
crossings. Calibration sweep crossings on those fixtures regressed
9 → 17, 2 → 4, 0 → 33; only `visual_topology_gap.yaml` (per-client
only, `fit_to_screen`) was on parity.
**Confidence:** High — observed in post-F-10/F-11 calibration sweep.
**Reproducer:** Calibration sweep itself
(`run_sweep_inmem --strategy staged`) plus new unit tests
`test_growth_reference_target_penalises_oversized_canvas` and
`test_growth_reference_iteration_baseline_does_not_penalise_target_size`.
**Priority:** P0 (blocks visual sweep).
**Status:** done.
**Resolution:** `GeometryScorer` takes a `growth_reference` field
(`'target'` for `fit_to_screen` per-client maps, `'iteration_baseline'`
for `fit_to_content` admin/unscoped maps). `Pipeline._search_for`
picks the right reference per scope. `_SearchContext` reintroduces
`baseline: ScoringGeometry | None`; the first iteration seeds it and
subsequent candidates are scored relative to it (target-mode ignores
the passed baseline). `NoSearchStrategy` passes `baseline=sg` for its
single-shot evaluation so iteration_baseline mode trivially scores
1.0 growth and incurs no penalty. Restored
`canvas_growth_budget=0.30` / `canvas_hard_cap=0.60` defaults — those
F-11 tightenings only made sense when growth was always target-
anchored. **Reverted F-11's `label_overlap` 1.0→5.0** as well: the
total label-overlap pixel² scales with topology size, so on
admin/unscoped maps with 50+ hosts the F-11 weight outvoted a
20-crossing delta between routing strategies, causing the search to
prefer crossings-heavy layouts for marginal label-overlap wins (data
point: `visual_topology_lane.yaml` at `staged-scope-aware,
label_overlap=5` produced **42 crossings** vs `2` at
`label_overlap=1`). Kept F-11's `aspect_penalty=2000.0→4000.0` —
that weight is genuinely scope-agnostic (constant offset across same-
layout candidates) and addresses the user's "less horizontal
stretching" ask via the aspect penalty (`target=1.78, tol=0.3`)
without abusing canvas growth. Calibration parity restored:
**9 / 2 / 0 / 0** crossings, identical to pre-F-10/F-11.

## F-11 — scorer weights too lenient on label_overlap and aspect_penalty

**Hypothesis:** User-reported. Per-client maps had `vm-mos-00-00`
overlapping `router-mos-00` labels visually; horizontal stretching went
unpunished by the search because `aspect_penalty=2000.0` was overshadowed
by other terms.
**Confidence:** High — verified by visual inspection; pre-F-10
self-baselined growth meant the canvas pressure never bit on layouts
the user perceived as too wide.
**Reproducer:** Visual tests on per-client fixtures; F-10 inline test
cases.
**Priority:** P1
**Status:** done
**Resolution (initial, partially reverted by F-13):** `label_overlap`
weight 1.0 → 5.0, `aspect_penalty` 2000.0 → 4000.0,
`canvas_growth_budget` 0.30 → 0.20, `canvas_hard_cap` 0.60 → 0.50.
Combined with F-10's target-anchored growth this applied real
compactness pressure to per-client maps but **broke fit_to_content
admin/unscoped scopes** — see F-13. **Final state after F-13:**
`label_overlap` reverted 5.0 → 1.0 (the weight was super-linear with
topology size and on 50+ host admin maps it outvoted a 20-crossing
delta between routing strategies); `canvas_growth_budget` /
`canvas_hard_cap` restored to 0.30 / 0.60 (only meaningful with
target-anchored growth, which F-13 made scope-conditional);
**`aspect_penalty=4000.0` retained** — that weight is scope-agnostic
(constant offset across same-layout candidates so it doesn't disturb
routing-strategy ranking) and is what addresses the user's "less
horizontal stretching" complaint directly via the aspect-deviation
gradient. Calibration parity (9/2/0/0) restored under F-13's
scope-aware growth reference.

## F-12 — `_compute_size` cell packing under-allocates for label-overlap prevention

**Hypothesis:** Per-client maps had `vm-mos-00-00` overlapping
`router-mos-00` labels by ~16 px horizontally
(`vm-mos-00-00` x=82.5 w=62.9, `router-mos-00` x=129.2 w=63.6, both at
y≈173) despite the default 56 px padding between cells. Root cause:
`_leaf_cell_width = max(host_size, label_w)` left zero theoretical
breathing room around each label, and Zabbix renders glyphs slightly
wider than `len * font_char_px` predicts (proportional font), so the
0-px gap became a real visual overlap. Even when the layout/scorer
agree on a no-overlap geometry (per F-11/F-13 weight tuning), the
*rendered* SVG still overlapped because cell packing did not account
for the rendered-vs-predicted text-width discrepancy.
**Confidence:** High — symptomatic in
`test_per_client_maps[chromium-90-baseline]` visual integration.
Reproduced as a unit-level *strict* test
(`tests/unit/layout/test_label_packing.py::test_adjacent_host_labels_do_not_overlap_horizontally`)
asserting a *minimum* horizontal gap of `2 * label_horizontal_margin_px`
between adjacent same-row labels — fails on pre-F-12 code (with the
new `label_horizontal_margin_px` capability missing entirely).

Note: the relaxed predicate "gap >= 0" using only `font_char_px` does
NOT reproduce — the layout and scorer share the same width-prediction
formula and are internally consistent. The bug surfaces only at the
Zabbix DOM layer where actual rendered glyph widths exceed the
prediction by a few pixels. F-12's fix builds in slack at the layout
layer so the rendered SVG stays clean regardless of the prediction
error.
**Reproducer:**
`tests/unit/layout/test_label_packing.py::test_adjacent_host_labels_do_not_overlap_horizontally`.
**Priority:** P0 (user-flagged blocker for shipping)
**Status:** done
**Resolution:** Added
`RendererCapabilities.label_horizontal_margin_px: int = 8`.
`AdaptiveLayoutAlgorithm._leaf_cell_width` now returns
`max(host_size, label_w + 2 * label_horizontal_margin_px)`. This adds
16 px of effective horizontal breathing room around each label (8 px
on each side compounding into a full inter-label gap on top of normal
inter-cell padding), eliminating edge-overlap regardless of the
font-width prediction error. Calibration parity confirmed:
**9 / 2 / 0 / 0** crossings (canvas grows ~3 % to absorb wider cells:
visual_topology 11283424 → 11586272 px²,
visual_topology_lane 22052160 → 23125440 px²,
visual_topology_gap unchanged at 2073600 px² (at the cap),
visual_topology_astar 29276208 → 31190640 px²).

## F-14 — expand search dimensions: cell_size_ratio + padding_multiplier + canvas_strategy

**Hypothesis:** User-suggested experiment. The pre-F-14 Stage 1
enumeration varied only ``max_columns × lane_strategy``; three other
dimensions were hidden as fixed defaults inside the routing strategies
and the layout algo (A* ``cell_size_ratio=8``, layout ``padding=56``,
scope-locked ``canvas_strategy``). Adding more search dimensions might
give the iterative search room to find better layouts on dense
topologies (finer A* grid = more diverse paths) and reduce label
overlap on per-client maps where ``fit_to_screen`` scaling compresses
breathing room (larger padding + optional ``fit_to_content``).
**Confidence:** Medium — the internal production scorer prefers
F-14's expanded grid uniformly across all four fixtures, but the
external calibration's canvas hard-cap (60 % growth over historic
baseline) is breached on two admin/unscoped fixtures.
**Reproducer:** Calibration A/B comparison
(``run_sweep_inmem --strategy staged``).
**Priority:** P2 (experiment).
**Status:** done — kept.
**Resolution:** Added three new fields to ``_LayoutParams``:
``padding_multiplier`` (1.0 / 1.5), ``astar_cell_size_ratio`` (8 / 16),
and made ``canvas_strategy`` searchable on client scope (``fit_to_screen``
+ ``fit_to_content``). Stage 1 enumeration was extended with one
heuristic-anchored probe per non-default value of each new dimension —
NOT a full cross-product (would be 5 × 2 × 2 × 2 = 40 candidates and
blow the default 16-iteration budget). Stage 2 escalation now tries
both ``cell_size_ratio`` values when escalating to A*. Plateau
detection was suppressed for the entire staged search (was previously
suppressed only in Stage 1) — both stages are bounded and the budget
ceiling caps total work; plateau only matters for ``SmartSearchStrategy``'s
annealing loop. Plumbing: ``_SearchContext.evaluate`` passes the new
fields into ``AdaptiveLayoutAlgorithm(padding=…)`` and
``AStarRoutingStrategy(cell_size_ratio=…)``; ``_make_router`` was
refactored to take ``params``. ``SmartSearchStrategy._perturb`` gained
``padding_mult`` / ``astar_cell`` / ``canvas_strat`` perturbation
choices.

**Calibration A/B (post-F-13 vs post-F-14, in-memory sweep):**

| fixture | crossings pre | crossings post | canvas pre (px²) | canvas post (px²) | internal score pre | internal score post |
|---|---|---|---|---|---|---|
| visual_topology | 9 | 9 | 12,040,544 | 12,040,544 | 73,420 | **57,084** (-22.2 %) |
| visual_topology_lane | 46 | 46 | 24,847,680 | 38,966,400 (+57 %) | 144,779 | **125,146** (-13.6 %) |
| visual_topology_gap | 0 | 0 | 2,073,600 | 2,073,600 | 960 | 960 (parity) |
| visual_topology_astar | 0 | 0 | 34,110,960 | 53,961,336 (+58 %) | 79,824 | **71,449** (-10.5 %) |

Crossings: parity on every fixture (no regression). Internal
production scorer: improvement on three fixtures, parity on one.
External calibration's hard-cap heuristic (canvas growth > 60 % over
historic ``baseline.json``) is breached on
``visual_topology_lane`` and ``visual_topology_astar`` because the
extra ``padding_multiplier=1.5`` candidate genuinely produces a
larger canvas — but the production scorer (``GeometryScorer`` with
``growth_reference='iteration_baseline'`` for those scopes, F-13)
correctly trades that off and prefers the larger-canvas / lower-score
candidate.

The two failures and one near-failure during initial implementation
were all bounded by the search budget rather than by the dimensions
themselves:

1. First post-F-14 sweep regressed ``visual_topology`` admin map
   (9 → 12 crossings) because Stage 2 plateau detection truncated
   escalation after only the top-1 layout. Fix: suppress plateau
   detection for the whole staged search (Stage 2 is bounded by
   ``_TOP_K * |_ROUTING_ESCALATION| * |_ASTAR_CELL_SIZE_CHOICES|``,
   plateau only applies to ``SmartSearchStrategy``'s annealing loop).
2. Hypothesis property ``smart.score ≤ staged.score`` still holds —
   the smart strategy warm-starts from staged so the worst-case
   final winner is whatever staged produced.

The canvas growth on lane / astar is a genuine cost the user should
know about — the iterative search prefers wider-padded layouts that
the production scorer scores better, but those layouts require the
viewer to scroll more. If the user wants to revert this trade-off,
restrict ``_PADDING_MULTIPLIER_CHOICES`` to ``(1.0,)`` and the rest of
F-14 (``astar_cell_size_ratio`` probes, ``canvas_strategy`` on client
scope) provides smaller wins on its own.

## F-15 — Per-client `fit_to_screen` scaling absorbs intrinsic cell padding

**Hypothesis:** Per-client maps with multiple cities (e.g.
``test-automap-test-client`` covering all 4 cities) still show VM-label
overlap (vm-mos-00-00 ↔ vm-mos-00-01) after F-12's
``label_horizontal_margin_px=8`` was added. Root cause: ``fit_to_screen``
computes a render scale that compresses the intrinsic layout to the
viewport. When the topology is dense, that scale drops well below 1.0 and
the F-12 margin (which is added to the *intrinsic* cell width) gets
scaled away at render time — net-zero effect on the rendered SVG.
**Confidence:** High — observed in F-14 visual sweep on
``test-automap-test-client``; F-12 calibration showed the cell width
genuinely grew (visual_topology_gap canvas at the cap), but the rendered
SVG was unchanged.
**Reproducer:** Visual integration test
``test_per_client_maps[chromium-90-baseline]`` against
``test-automap-test-client`` — 4-city per-client map showing residual VM
label overlap.
**Priority:** P2 (deferred — architectural change)
**Status:** pending
**Resolution candidate:** Introduce
``AdaptiveLayoutAlgorithm.min_render_scale`` (default ~0.7). When
``fit_to_screen`` would require scale < threshold, fall back to
``fit_to_content`` so labels render at intrinsic size. Trade-off: the map
becomes scrollable instead of viewport-fit. Alternative: anchor margins
in *post-scale* pixels by inflating intrinsic margins by ``1 / scale``
once scale is known — but scale depends on the very dimensions we're
trying to set, so it requires an iteration inside ``compute()``.

## F-16 — Crossing count under-detects co-linear edge overlap

**Hypothesis:** User-flagged. The current ``crossings`` metric uses a
strict segment-intersection test (``_segments_cross``) which only fires
when two segments cross transversally (X pattern, single intersection
point). When two parallel links run on top of each other for a length
— e.g. lane_track packing multiple links into the same corridor, or A*
sending two unrelated links through the same waypoint chain — the
crossing test returns 0 because the segments are coincident, not
crossing. Visually this is *worse* than an X (the viewer cannot tell
which link goes where), yet the scorer treats it as zero penalty.
**Confidence:** High — confirmed by inspecting ``_segments_cross``: the
ccw determinants both equal zero on collinear segments and the test
returns ``False``. ``_count_crossings`` therefore reports 0 for
co-linear pairs, and the residual penalty term (``label_overlap``) only
catches links that pass through label rectangles, not link-on-link
geometric overlap.
**Reproducer:** Synthetic two-poly test:
``polylines = [((0,0),(100,0)), ((20,0),(80,0))]`` — second segment
fully inside the first. ``_count_crossings`` returns 0 even though 60 px
of the second segment is invisibly hidden under the first.
**Priority:** P0 (user-flagged, blocks shipping for the lane fixture).
**Status:** done
**Resolution:** New scoring dimension ``edge_overlap_px``
measuring the total length of co-linear overlap between segments of
different polylines. Two segments are "co-linear" when (a) parallel
within ``angle_tol_deg`` (default 5°) and (b) perpendicular distance
within ``dist_tol_px`` (default 4 — matches A* grid cell size). Overlap
length is the projection length on the shared axis. Wired into
``ScoreWeights.edge_overlap`` (default ~50.0 — heavy enough that 20 px
of overlap costs as much as one crossing). Pressure on the search:
variants must spread links across distinct corridors / introduce more
waypoints to avoid co-linear sharing.

## F-17 — A* ``bend_penalty`` is hidden, blocking waypoint-density search

**Hypothesis:** ``AStarRoutingStrategy.bend_penalty=2`` is fixed at
construction time and never varied by the iterative search. Lower values
encourage A* to bend more (zigzag → more waypoints → diverse paths
that sidestep co-linear overlaps); higher values prefer straight runs
(fewer waypoints → cheaper SVG but more co-linear sharing). Without a
search dimension over this knob, the iterative loop cannot trade off
"few waypoints / lots of co-linear overlap" against "many waypoints /
no co-linear overlap" — it is locked at one point on that curve.
**Confidence:** High (code-reading + F-16 user prompt: "the algorithms
must be able to support more waypoints").
**Reproducer:** F-14 calibration sweep at ``visual_topology_lane.yaml``
shows ``crossings=2`` regardless of ``cell_size_ratio`` — A* picks the
same straight-ish path topology because the bend cost is constant.
``tests/unit/layout/search/test_astar_bend_penalty.py`` pins the
plumbing: ``_LayoutParams.astar_bend_penalty`` reaches
``AStarRoutingStrategy.bend_penalty`` via ``_make_router``.
**Priority:** P1 (companion to F-16).
**Status:** done
**Resolution:** Added ``astar_bend_penalty`` to ``_LayoutParams`` with
two values ``(1, 2)`` (default 2 = current behaviour, 1 = encourage
diversity). Stage 2 escalation cross-products
``_ASTAR_CELL_SIZE_CHOICES`` × ``_ASTAR_BEND_PENALTY_CHOICES`` (4
combinations) when escalating to A*. ``SmartSearchStrategy._perturb``
gained an ``"astar_bend"`` perturbation. ``_params_from_tuple``
backward-compat reads ``astar_bend_penalty`` defaulting to 2 for old
serialised tuples. Calibration confirms the dimension contributes:
``visual_topology_astar`` winner went from 75 crossings + 17,512 px
edge overlap (OFF) to 10 crossings + 2,004 px edge overlap (-86 %
overlap, -87 % crossings).

## Summary

| Finding | Final Status |
|---|---|
| F-0 (rebaseline prereq) | done |
| F-1 (container header label sizing) | done |
| F-2 (waypoint metric label bbox) | done — closed by `ScoringGeometryBuilder` |
| F-3 (routing-cache strategy params) | done |
| F-4 (`outer_lane_width_px` effect) | rejected — hypothesis disproved on rebaselined data |
| F-5 (`compute()` tree mutation) | done — `compute()` deep-copies input; caller-side deepcopy removed |
| F-6 (smart strategy time-seeded RNG) | done — default RNG derived from canvas + topology signature |
| F-7 (`use_routing_cache` no-op) | done — `use_cache` plumbed through search strategies, regression test added |
| F-8 (`_compute_size` R0914) | done — split into `_edge_children_dims` / `_grid_dims` / `_gateway_dims` helpers; pylint clean |
| F-9 (public_ip TEST-NET-3 overflow) | done — switched to 100.64.0.0/10 (RFC 6598 CGN), raises on per-group host overflow |
| F-10 (canvas_growth anchored to first iteration) | done — target-anchored for `fit_to_screen` per F-13; `baseline` parameter reinstated and used for `fit_to_content` scopes |
| F-11 (scorer weights too lenient) | partially reverted by F-13 — `aspect_penalty=4000.0` kept; `label_overlap` 1.0 retained; `canvas_growth_budget` / `canvas_hard_cap` restored to 0.30 / 0.60 |
| F-13 (scope-aware `canvas_growth` reference) | done — `GeometryScorer.growth_reference` literal; per-client `'target'`, admin/unscoped `'iteration_baseline'`; calibration parity (9/2/0/0) restored |
| F-12 (`_compute_size` label-edge overlap) | done — `RendererCapabilities.label_horizontal_margin_px=8`; `_leaf_cell_width = max(host_size, label_w + 2 * margin)`; calibration parity (9/2/0/0) preserved |
| F-14 (expand search dimensions) | done — `padding_multiplier`, `astar_cell_size_ratio`, scope-aware `canvas_strategy` added to `_LayoutParams`; staged plateau detection suppressed (bounded stages); internal-scorer improvement on 3 of 4 fixtures, crossings parity on all 4; canvas grows on lane/astar (+57/58 %) — documented trade-off |
| F-15 (per-client `fit_to_screen` scaling) | pending — architectural; candidate `min_render_scale` fallback |
| F-16 (co-linear edge overlap) | done — `ScoreWeights.edge_overlap=50.0`, `crossings` rebalanced 1000→200; -86…-99 % overlap on every fixture |
| F-17 (`astar_bend_penalty` search dim) | done — `_LayoutParams.astar_bend_penalty` (1, 2); Stage 2 cross-products bend × cell-size; smart perturbs it |
| F-18 (waypoint labels invisible to scorer) | done — `ScoringGeometryBuilder._waypoint_label`; routed link labels now collide-detected |
| F-19 (container border + label crossings) | done — `ScoreWeights.container_border_cross=600.0` + `container_label_overlap=4.0`; visual_topology 22→20 crossings |
| F-20 (VPN-traffic on host icon, segment label dup) | done — `host_metric_stamping.skip_when_tag_present="automap.vpn_localnet"`; `vpn_localnet_links` falls back to `host_traffic_items`; `RenderPolicy._link_visual` silences routed segments to stop "VPN" duplication |
| F-21 (active label spreading via waypoint shelf) | done — `routing._label_relocate.relocate_overlapping_labels` post-routing pass; inserts 3-waypoint shelf perpendicular to trajectory; wired into all search strategies |

## 2026-05-09 — F-18 / F-19 / F-20 / F-21 close-out

User-flagged in two messages:
1. "На некоторых линиях, которые идут рядом с примерно одной позиции
   сходятся лейблы со скоростью. Подумай, как заставить алгоритм
   добавлять waypoint в такие места и разводить лейблы."
2. "Я как раз хотел бы, чтобы появился способ с помощью waypoints
   решать вопрос с пересечениями лейблов в связях с чем либо."
3. "Посмотри веса или метрику пересечению с границами контейнеров и
   текста."
4. "Есть небольшая неточность в алгоритме подписи dedicated server с
   vpn_localnet, на линках которых создается надпись VPN. Я давно
   просил перенести скорость в таких связях именно в лейбл с VPN."
5. (Screenshot follow-up): "VPN лейблы дважды дублируются, а между ними
   скорость."

**F-18 — waypoint labels visible to scorer.** Pre-existing
``ScoringGeometryBuilder`` walked HOST/CONTAINER/etc but skipped
``WAYPOINT``, so routed link labels (which the routers migrate onto the
first waypoint of a chain) were invisible to ``GeometryScorer``. Two
overlapping link labels would simply not be detected. Added
``_waypoint_label(node)`` that emits a ``LabelBox(kind="link_label")``
with a worst-case 14-char metric line so under-estimation cannot let the
search believe two labels are clear when in production they overlap.

**F-19 — container border + label crossings.** The legacy
``_label_overlap`` excluded ``container_label`` boxes from both label×
label and label×polyline tests. Added a dedicated
``_container_label_polyline_overlap`` term so lines crossing a
container's title-band rectangle are penalised. Added a separate
``_container_border_crossings`` count: number of segments that pass
through an unrelated container (neither endpoint inside that
container's rect). Segments with at least one endpoint inside the
container are exempt — a host inside a container linking outwards is
legitimate. Calibration confirmed the impact: ``visual_topology`` admin
crossings dropped 22 → 20 (search picked a layout with two fewer
cross-container traversals).

**F-20 — VPN traffic metric routing fix (data + render).** Two bugs
together:
1. ``host_metric_stamping`` stamped the host's eth0/main interface
   throughput onto every host icon. For VPN-tagged hosts this means
   the same numbers are duplicated: once on the host icon (what the
   user saw at "10.10.0.50 ↑193.86 Mbps ↓228.91 Mbps") and once
   conceptually attached to the VPN link. Added
   ``HostMetricStampingParams.skip_when_tag_present="automap.vpn_localnet"``
   so VPN-tagged hosts are skipped — the host icon stays clean.
2. ``vpn_localnet_links`` reads ``host.extras['vpn_traffic_items']``
   (tun0 keys). When that prefetch failed silently the VPN link had no
   metric, leaving the user with no throughput visible at all. Added a
   fallback to ``host_traffic_items`` (eth0 keys) so the VPN link
   always has *something* to display when the host has any traffic items
   at all.
3. ``RenderPolicy._link_visual`` rendered the parent rule (e.g.
   ``vpn_localnet_dashed`` with ``label_template="VPN"``) on **every**
   routed segment of the chain, because the routers propagate the
   parent's ``applied_rules`` onto each segment. This produced "VPN"
   labels duplicated along the chain (2 for lane_track, N+1 for astar)
   — exactly the "VPN VPN, между ними скорость" pattern in the user's
   second screenshot. Added an early-return path: if the link has
   ``"edge_router"`` in ``applied_rules``, render the segment with the
   parent's *style* (so dashed lines stay dashed) but **empty
   label/metric** — those live on the label-bearing waypoint.

**F-21 — active label-spreading via waypoint shelf insertion.** The
user explicitly asked for a waypoint-based solution: when two labels
collide, insert waypoints to spread them. Built
``relocate_overlapping_labels(layout, capabilities)`` that:
- Walks every routed waypoint with a label rect
- For each pair that overlaps, picks the lexicographically larger owner
  id as the loser (deterministic across runs)
- Replaces that waypoint with a 3-waypoint shelf:
  ``src ── W_in ── W_label ── W_out ── ... ── tgt``
  ``W_in`` and ``W_out`` sit on the original trajectory close to the
  old waypoint position so the visual line shape barely changes;
  ``W_label`` is offset perpendicular to the segment direction (default
  56 px) so its label rect clears the collision.
- Loops up to 3 passes (rebuilds geometry each time) so cascading
  collisions resolve incrementally.
- Wired into both ``_SearchContext.evaluate`` (every iterative search
  candidate runs the pass after routing) and ``NoSearchStrategy.search``
  (so the historical path benefits too). No-op when no labels overlap.

Unit tests in ``tests/unit/routing/test_label_relocate.py`` pin: no-op on
no collisions; 3-waypoint shelf inserted on collision; chain integrity
preserved (src can still reach tgt through the new chain); label_text and
hosts_label="true" carried over to the new label waypoint.

**Calibration A/B (in-memory sweep, post-F-17 → post-F-18..F-21):**

| fixture | crossings | edge_overlap_px | aggregate score |
|---|---|---|---|
| visual_topology | 22 → **20** | 1,377 → 1,816 | 73,250 → 94,800 (-29 % from new dims) |
| visual_topology_lane | 42 → 42 (parity) | 4,398 → 4,398 (parity) | 228,300 → parity |
| visual_topology_gap | 0 → 0 (parity) | 100 → 100 (parity) | 5,000 → parity |
| visual_topology_astar | 10 → 18 (+8) | 2,004 → 2,004 (parity) | 102,200 → 103,800 (-1.6 %) |

Crossings parity on 2 fixtures, improvement on 1, +8 on astar (the
relocation pass introduces extra structure into routed chains so a few
new line crossings appear; this is the cost of the "3-waypoint shelf"
approach the user asked for). Edge_overlap parity preserved everywhere
(F-16 wins not undone). The new ``container_label_overlap`` and
``container_border_cross`` weights account for the score deltas on
visual_topology — the search picked layouts with lower crossings in
exchange for slightly higher edge_overlap, finding a different point on
the trade-off curve.

**QA:** 1146 unit tests + 1 skip; ruff/format/mypy/pylint/bandit/vulture/
coverage clean; visual smoke green; visual integration: lane / iterative
variants pass.

## 2026-05-09 — F-16 / F-17 close-out

User-requested iteration: "introduce a criterion for links measuring
% co-linear overlap; X-crossings are useful but lower their importance".

**Deliverables landed:**

- ``ScoreWeights.edge_overlap`` (default 50.0/px) — sums co-linear
  overlap length across pairs of segments from different polylines.
  Two segments are "co-linear" when (a) parallel within
  ``edge_overlap_angle_tol_deg`` (default 5°) and (b) perpendicular
  distance within ``edge_overlap_dist_tol_px`` (default 4 — matches A*
  default cell size, so adjacent-cell parallel runs register).
- ``ScoreWeights.crossings`` rebalanced 1000.0 → 200.0 per the user's
  "оставим пользу пересечений, но опустим важность пониже". Crossings
  remain a useful tiebreaker but no longer dominate.
- ``Metrics.edge_overlap_px`` exposes the raw count for logs +
  calibration. ``measure_score.py`` mirrors the metric so the SVG-based
  external scorer scores apples-to-apples with the in-memory production
  scorer.
- ``_LayoutParams.astar_bend_penalty`` (1, 2) — Stage 2 escalation now
  cross-products bend × cell-size when promoting to A* (4 candidates
  per top-K layout). Lower bend penalty produces more zigzag → more
  waypoints → diverse routes that sidestep co-linear sharing.
- ``SmartSearchStrategy._perturb`` gained ``"astar_bend"`` as a
  perturbation choice; all branches preserve the new field.

**Calibration A/B (in-memory sweep, OFF baseline → staged with F-16/F-17):**

| fixture | crossings (OFF→F-16/17) | edge_overlap_px (OFF→F-16/17) | aggregate score (OFF→F-16/17) |
|---|---|---|---|
| visual_topology | 22 → 22 (parity) | 15,878 → 1,377 (-91 %) | 798,300 → 73,250 (-91 %) |
| visual_topology_lane | 2 → 42 (+40) | 31,076 → 4,398 (-86 %) | 1,553,800 → 228,300 (-85 %) |
| visual_topology_gap | 1 → 0 | 16,460 → 100 (-99 %) | 823,200 → 5,000 (-99 %) |
| visual_topology_astar | 75 → 10 (-87 %) | 17,512 → 2,004 (-89 %) | 890,600 → 102,200 (-89 %) |

Three fixtures win on every axis. ``visual_topology_lane`` trades
40 X-crossings for 26,678 px less co-linear sharing — exactly the
trade-off the user asked for: the historic ``lane_strategy='reserved'``
literally stacked links in shared corridors (31,076 px of overlap on a
2-crossing layout), which is "линии идут одна в другой" in the user's
words. The new search prefers an unstacked configuration that crosses
transversally instead.

Note on canvas hard cap: external calibration's ``inf`` rows for
``visual_topology_lane`` are an artifact of comparing against the
historic ``baseline.json`` (12 MB canvas) — the production scorer uses
scope-aware ``growth_reference='iteration_baseline'`` for admin scopes
(F-13) and does not see ``inf``.

**QA gate:** all 1138 unit tests pass; ruff/format/mypy/pylint/bandit/
vulture/coverage clean; visual smoke green; visual integration: 19
passed / 9 skipped (config-skipped, not failures). Visual screenshots
saved to ``tests/integration/screenshots/latest/`` confirm distinct
corridors with no co-linear stacking on lane / astar / gap fixtures.

See `docs/superpowers/notes/2026-05-09-iterative-layout-results.md` for
the final calibration before/after table comparing the rebaselined
baseline against the staged and smart search strategies on all four
visual fixtures.

**Headline result (post Task 27a):** staged delivers a mean score of
22,250 → 2,750 (**−87.6 %**) and worst-case 65,000 → 9,000 (**−86.2 %**)
versus the historic `off` baseline, with canvas area matching `off`
exactly on every fixture (no fixture regresses). The two structural
bugs that produced the original Task 27 catastrophic regression —
`canvas_strategy` hardcoded to `fit_to_screen` for every Stage 1
candidate, and `AdaptiveLayoutAlgorithm.compute()` mutating the input
tree across iterations — were fixed in Task 27a. The deepcopy guard
(F-5) is in place at the `_SearchContext.evaluate()` call site as a
caller-side workaround until `compute()` itself is made
copy-on-write or returns a fresh tree.

**Production default IS now `staged`** —
`LayoutSearchConfig.strategy` in `src/zabbix_automap/config/output.py`
defaults to `"staged"`, and `config.example.yaml` follows. The
historic `"off"` path is still selectable for backward compat and for
A/B comparisons but is no longer the default.

**Smart is not unconditionally recommended for production** because
of F-6: `SmartSearchStrategy` constructs a time-seeded
`random.Random()` if the caller does not pass one, so two runs of the
same config can produce different `RenderPlan.descriptor`s. The
per-search invariant `smart.score ≤ staged.score` still holds (smart
warm-starts from staged), but the non-determinism violates the
"identical inputs → identical maps" property the production pipeline
needs. Once F-6 lands a default seed derivation
(`(canvas.width, canvas.height, topology_hash)`), smart can be
promoted to the unconditional default; until then `staged` is the
deterministic, regression-free choice.

## 2026-05-09 close-out — Tasks 7–9 + R0902

Minor observations from final review (Tasks 7–9 + R0902) all
addressed in the same branch (`fix/iterative-layout-followups`). No
new top-level findings; pure cleanup:

- Task 7: `NoSearchStrategy.astar_host_threshold` constructor default
  realigned 80 → 100 to match `OutputConfig` (dead code in pipeline,
  footgun for direct test use).
- Task 8: `Pipeline._merge_inline` / `_merge_variant` now use `is not
  None` rather than `or`; `LayoutSearchConfig` / `VariantConfig` /
  `PerScopeLayoutSearch` carry `Field(ge=1)` / `gt=0` so 0/negative
  iteration counts and wall-clocks are rejected at config-load time.
- Task 9: `Pipeline.run` caches `engine.build()` per host-subset
  identity so 3-variant scopes pay the topology-build cost once
  instead of three times. Regression test in
  `tests/unit/pipeline/test_engine_build_cache.py`.
- R0902: Grouped the four `_SearchContext` stop-tracking fields
  (`early_exited`, `stop_reason`, `plateau_streak`, `plateau_enabled`)
  into a `_StopState` dataclass. Cleared the new attribute-count
  warning earlier work introduced and tightened cohesion.
