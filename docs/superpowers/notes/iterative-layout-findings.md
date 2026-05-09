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
**Reproducer:** Re-run iter 6 sweep on rebaselined fixtures.
**Priority:** P1
**Status:** pending
**Resolution:** TBD
