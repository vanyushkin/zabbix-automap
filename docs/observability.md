# Visual Quality Observability

This project ships with three CLI commands for debugging layout and calibration issues:
`doctor`, `explain`, and `sensitivity`. Use them in this order when something looks
wrong in a generated map.

## When to use each command

```
A regression is reported / a screenshot looks wrong
│
▼
1. Run `doctor <fixture.yaml>`
   → Outputs heuristic warnings + suggested knobs to adjust.
   → If the problem is clear from doctor output, adjust the knob and re-run.
│
▼
2. Run `explain <fixture.yaml> [--map <name>]`
   → Full per-map scoring breakdown (which axis dominates, which weight×metric terms).
   → Use `--what-if "knob=value"` to preview an adjustment without recalibrating.
│
▼
3. Run `sensitivity <fixture.yaml>`
   → Auto-perturbs each knob ±50%, reports which are most influential.
   → Confirms that the knob you identified actually moves the needle.
│
▼
4. Adjust weights in config, re-run pipeline, verify witnesses pass.
   → `scripts/test unit tests/integration/calibration/test_visual_witnesses.py`
```

## Command reference

### `zabbix-automap doctor <fixture.yaml>`

Heuristic health check. Runs the full pipeline in dry-run mode, then fires a set of
threshold-based heuristics from `knob_registry.py` against the scoring result. Reports
warnings and names the most relevant knob for each issue.

```
$ .venv/bin/zabbix-automap doctor tests/integration/fixtures/visual_topology_default.yaml

⚠ [test-automap-test-client] label_clarity dominates score (88.7%). Biggest term: container_label_overlap (contributes 600860: raw 1.397e+05 x weight 4.3)
   → knob `container_label_overlap`: if value seems off, the suggested knob is the dominant lever for this axis
⚠ [test-automap-test-client] host labels overlap by 96648 px² (threshold 5000 px²)
   → knob `host_label_overlap`: bump 1.5-2x if visually severe
⚠ [test-automap-test-client] link-speed labels overlap by 3888 px² (threshold 1000 px²)
   → knob `link_label_overlap`: bump 1.5x if visually severe; but watch for regression where bumping crowds host labels
⚠ [test-automap-admin-overview] label_clarity dominates score (88.9%). Biggest term: container_label_overlap (contributes 226756: raw 5.273e+04 x weight 4.3)
   → knob `container_label_overlap`: if value seems off, the suggested knob is the dominant lever for this axis
⚠ [test-automap-admin-overview] host labels overlap by 102344 px² (threshold 5000 px²)
   → knob `host_label_overlap`: bump 1.5-2x if visually severe
```

If doctor outputs no warnings, the heuristics see nothing obviously wrong. That is a
green light to check the screenshots manually or run witnesses.

### `zabbix-automap explain <fixture.yaml> [--map <name>] [--what-if "k=v"] [--json]`

Per-fixture deep-dive. Shows the winner score broken down by scoring axis, and within
each axis, by individual `weight × metric` terms. Also shows the top-3 rejected
candidates and how they differed from the winner.

```
$ .venv/bin/zabbix-automap explain tests/integration/fixtures/visual_topology_default.yaml --map admin

=== Fixture: visual_topology_default ===
Maps: test-automap-admin-overview
Enrichment: 16 hosts; sources: recorded=16
Topology: 77 rule applications; counts: dedicated_servers=9, hypervisor.subnet_subblocks=6,
          initial_placement=27, internet.clouds=20, internet.peer_links=3,
          localnet.placement=8, router.inner_placement=2, vpn_localnet_links=2

--- test-automap-admin-overview ---
Canvas: target *x* (1.77), actual 5036x2976 (1.69), aspect_dev=0.00

Winner score: 400015
  link_clarity              36324  (9.1%)
    crossings                           600  (12 × 50) [connectivity]
    edge_overlap                      35724  (229 × 156) [connectivity]
  label_clarity            355688  (88.9%)
    host_label_overlap                51172  (1.023e+05 × 0.5) [readability]
    link_label_overlap                77760  (3888 × 20) [readability]
    icon_label_overlap                    0  (0 × 1) [readability]
    container_label_overlap          226756  (5.273e+04 × 4.3) [readability]
  container_respect          7056  (1.8%)
    container_border_cross             7056  (24 × 294) [connectivity]
  canvas_fit                  947  (0.2%)
    aspect_penalty                        0  (0 × 2.2e+05) [structure]
    canvas_growth                        25  (0.02467 × 1000) [structure]
    cluster_aspect_penalty              885  (0.8935 × 990) [structure]
    parent_fill_penalty                  37  (3.74 × 10) [structure]

Top-3 alternative candidates (not chosen):
  alt#1: score=478017 (Δ +78002) — gap_fill 4228x2448
    Δlink_clarity -35774
    Δlabel_clarity +114366
    Δcontainer_respect -588
    Δcanvas_fit -1
  Pareto front: 3 member(s)
```

Reading the output:

- Each indented line is `term_name  contribution  (raw_metric × weight) [layer]`.
- The axis percentages tell you which dimension dominates the score.
- A high percentage on one axis (>75%) is the same signal doctor's "dominates" warning
  fires on.

#### The `--what-if` flag

Preview what the scores would look like with a different weight value, without
re-running calibration. Useful for sanity-checking an adjustment before committing it.

```
$ .venv/bin/zabbix-automap explain tests/integration/fixtures/visual_topology_default.yaml \
      --map admin --what-if "aspect_penalty=400000"

--- test-automap-admin-overview ---
Winner score: 400015
  ...
  canvas_fit                  947  (0.2%)
    aspect_penalty                        0  (0 × 4e+05) [structure]   ← overridden
    canvas_growth                        25  (0.02467 × 1000) [structure]
```

Note that `--what-if` does NOT re-run the layout search with the new weight; it only
re-scores the existing winner candidate. If you want the search to explore with the new
weight, update the config and re-run `zabbix-automap map` or a full calibration run.

### `zabbix-automap sensitivity <fixture.yaml> [--perturbation-pct 0.5] [--json]`

Auto-perturbs each knob ±50% (configurable with `--perturbation-pct`), re-scores
the same candidate, and reports which knobs move the score the most. Output is a
ranked Markdown table plus a per-map top-3 summary.

```
$ .venv/bin/zabbix-automap sensitivity tests/integration/fixtures/visual_topology_default.yaml

=== Sensitivity: visual_topology_default ===

Baseline winner scores:
  test-automap-test-client: 819510
  test-automap-admin-overview: 400015
  test-automap-global: 400015

| knob                    | layer        | direction | perturbed_value | Δ test-automap-admin-overview | winner changed? |
|-------------------------|--------------|-----------|-----------------|-------------------------------|----------------|
| container_label_overlap | readability  | -50%      | 2.15            | -113378 (-28.3%)              | no             |
| container_label_overlap | readability  | +50%      | 6.45            | +113378 (+28.3%)              | no             |
| edge_overlap            | connectivity | -50%      | 78              | -17862 (-4.5%)                | no             |
| link_label_overlap      | readability  | -50%      | 10              | -38880 (-9.7%)                | no             |
...

## Top 3 most sensitive knobs per map
- test-automap-admin-overview:
  - container_label_overlap (max |Δ|=113378, layer=readability)
  - link_label_overlap (max |Δ|=38880, layer=readability)
  - host_label_overlap (max |Δ|=25586, layer=readability)
```

Use the "winner changed?" column to find knobs where the perturbation flips the search
to a different candidate — those are the highest-leverage adjustments.

## Reference: scoring knobs

See [docs/scoring-knobs.md](scoring-knobs.md) — per-knob cheatsheet covering visual
symptom, default, search range, and most sensitive fixtures for all 11 weights.

## Regenerating scoring-knobs.md

The "Most sensitive fixtures" data in `docs/scoring-knobs.md` is auto-generated.
Run the following after adding or changing knobs to keep it accurate:

```bash
scripts/regen-scoring-knobs-doc
```

The script runs sensitivity sweeps on the three canonical fixtures
(`visual_topology.yaml`, `visual_topology_default.yaml`,
`visual_topology_iterative.yaml`) and updates the sections between
`<!-- BEGIN AUTO-GENERATED: <knob> -->` / `<!-- END AUTO-GENERATED: <knob> -->`
markers. Hand-written sections (visual symptoms, calibration history) are
preserved — only sensitivity data is regenerated.

Runs entirely in-memory (no Docker required). Takes ~5 minutes for the
full 3-fixture × 14-knob × 2-direction sweep.

## Witness tests

`tests/integration/calibration/test_visual_witnesses.py` contains hard property
tests. Each pins a class of regression that was introduced and fixed during Phases A-G.
If a witness fails, the failure message tells you which regression class you reintroduced.

Run them with:

```bash
scripts/test unit tests/integration/calibration/test_visual_witnesses.py
```

Witnesses are fast (no Docker, no live API) — they replay recorded scoring geometry
from the fixture YAML and check hard numeric bounds.

### Phase G hard-error witnesses (G2 + G5)

Phase G added three new hard-error metrics that surface previously-blind layout issues.
Unlike calibration weights, these are geometry invariants — non-zero values mean a
layout bug, not a calibration issue:

- **`child_overflow_penalty`** (G2): child container rect extends past parent bounds.
  Witness `test_no_child_overflow_in_canonical_fixtures` pins this to 0 across all
  canonical fixtures. Non-zero → investigate `adaptive.py` containment geometry.
- **`host_outside_container_penalty`** (G2): host or cloud element center lies outside
  every container. Witness `test_no_host_outside_container_in_canonical_fixtures` pins
  to 0. Non-zero → check `geometry_hint` right-edge placements in `adaptive.py`.
- **`scale_floor_penalty`** (G5): layout scale < 0.5 (icons overlap padding; map
  unreadable). Witness `test_admin_overview_scale_above_floor` ensures admin-overview
  never triggers this. A separate known-issue marker
  `test_test_client_scale_floor_triggers_known_canvas_too_small` pins the test-client
  map as a known canvas-too-small case — that test EXPECTS the trigger to fire.

All knob entries and `doctor` heuristics are documented in `knob_registry.py` and
`docs/scoring-knobs.md`.

## Doctor overflow heuristics (G2)

`doctor` flags element-position overflow as ERROR severity. These should never occur
in healthy layouts — any non-zero value is a layout geometry bug, not a calibration
issue.

- **`child_overflow_penalty`**: fires when any child container rect extends beyond its
  direct parent's bounds (in px²). Discovered in `visual_topology_default`:
  `SPb` overflows `Russia` by 16 px on the right edge.
- **`host_outside_container_penalty`**: fires when any host/leaf element center lies
  outside every container in the tree. Discovered: 6 Internet clouds placed past the
  city container right-edge in admin-overview.

When these fire, the correct action is to investigate geometry accounting in
`adaptive.py`, not to adjust the knob value.

## Doctor scale-floor heuristic (G5)

`doctor` fires ERROR when the layout scale is below 0.5 (`scale_floor_penalty`).
A scale below 0.5 means the 24 px icons (smallest supported size) are placed closer
together than their padding allows — the map is visually unreadable even before any
overlap with labels or links is considered.

The error summary infers the approximate scale from `0.5 - raw_metric` and points
directly at the root cause and the actionable fixes:

```
✗ [test-automap-test-client] layout scale ≈ 0.23 (below 0.5 floor);
    icons overlap their padding — map is unreadable
  → knob `scale_floor_penalty`: increase canvas dimensions OR set
    canvas_strategy='fit_to_content' OR reduce topology scope (split into
    per-client maps). Bumping the knob does NOT fix root cause.
```

**Root cause options** (in order of preference):
1. **Increase canvas dimensions** (`output.layout_search.canvas.width` / `.height`
   in the per-scope config block).
2. **Switch to `fit_to_content`** canvas strategy — the canvas grows with the topology
   instead of being clamped to a fixed viewport.
3. **Split into per-client maps** (`output.per_client_maps: true`) — each client's
   map is smaller and can fit within a reasonable canvas.

**Knob tuning**: `scale_floor_penalty` is a diagnostic alarm knob, not a layout knob.
Raising it makes the signal louder in the score breakdown but does not change the map
appearance. Lowering it below the default (2M) silences the alarm even when the issue
is present — this is rarely the right approach.

## Metric semantics history

### H1 (Phase H): segment-length-inside-rect overlap measurement

`_segment_in_rect_pixels` was replaced with a Liang-Barsky line-rect clip that
returns the integer Euclidean length of the clipped segment instead of the bbox area
(`dx * dy`) of the clipped bounds.

**Why it matters**: The bbox approximation overcharged diagonal lines through wide,
thin rects. A diagonal through a 2476×24 container title band reported ~48 000 px²,
but the actual line-pixels visible inside that band was ~30 px. This caused
`container_label_overlap` to dominate 84-98% of total score, starving `link_clarity`,
`container_respect`, and `canvas_fit` of meaningful signal.

**Effect on raw metrics**: `container_label_overlap`, `link_label_overlap`,
`host_label_overlap`, and `icon_label_overlap` raw values dropped 100-1000x universally
across all fixtures. Calibration baseline was regenerated (H1). Weights will be
recalibrated upward in H4 to restore meaningful pressure across axes.

**Before H1**: `container_label_overlap` dominated at 84-98% of total score on
canonical fixtures. **After H1**: `label_clarity` contributes 2-38% depending on
fixture, with `link_clarity` (40-60%) and `canvas_fit` (7-31%) now able to exert
real pressure.

### J1 (Phase J): gap_fill fallback waypoints at perpendicular offset

When `gap_fill` cannot find a free canvas area near a link midpoint, it previously
skipped waypoint creation entirely, letting Zabbix draw a straight line with the label
at the midpoint. On cramped layouts where multiple links failed this way, all their
labels landed at nearly-identical midpoints and stacked on top of each other.

**J1 fix**: on bitmap-full fallback, a waypoint is still created at the midpoint plus
a deterministic perpendicular offset derived from a hash of `(source_id, target_id)`.
Different links get different offsets (±20–50 px range), so labels spread out instead
of stacking. The offset is stable across reruns (same link, same position).

**Effect**: For the `test-client` fixture with a cramped 1920×1080 canvas, the
fallback-waypoint collision count dropped from the theoretical maximum (all labels at
the same midpoint) to 0 — verified by the J1 in-memory check in
`tests/unit/routing/test_gap_fill_fallback_offset.py`.

Calibration baseline was regenerated (J1) to absorb the scoring change from having
more waypoints routed in dense maps.

### H2 (Phase H): Multivariant scopes honour per-variant canvas

When a scope has multiple variants configured (`per_scope_layout_search.<scope>.variants: [...]`),
the layout algorithm now uses `canvas_strategy='fit_to_screen'` so each variant's configured
canvas dimensions are honoured. Prior to H2, all variants produced identical content-bbox-derived
canvases.

Affects scopes: `admin`, `unscoped`. (`client` was already `fit_to_screen`.)

### M1 (Phase M): Per-variant canvas_strategy override

When a multi-variant scope has a topology that doesn't fit at any icon-size + column
combination within the configured canvas (e.g. 6 cities × 10 hosts each on a 1920×1080
variant), all variants overflow to 24 px / 1 col and the `scale_floor_penalty` fires.

**Fix**: add `canvas_strategy: fit_to_content` to the specific variant in the fixture or
config. This overrides both H2's `is_variant` inference and the scope-based default, so
the canvas grows with the topology — no scale_floor warning, all icons readable:

```yaml
output:
  per_scope_layout_search:
    unscoped:
      variants:
        - name: office
          canvas: { width: 1920, height: 1080 }        # fit_to_screen (default for variants)
        - name: wall_fit_content
          canvas: { width: 7680, height: 4320 }
          canvas_strategy: fit_to_content              # M1: canvas grows with topology
```

The override is opt-in per variant. Variants without `canvas_strategy` keep the existing
`is_variant` behaviour (fit_to_screen, honoured configured canvas dimensions).

## Metric correlation investigation (Phase M2)

`scripts/scoring-correlation` runs sensitivity sweep across canonical fixtures
and outputs a Pearson correlation matrix between calibration knobs. Use this
to identify which metrics measure related visual signals.

**Excluded**: safety-net metrics (`child_overflow_penalty`,
`host_outside_container_penalty`, `scale_floor_penalty`) — they're zero on
canonical fixtures by design.

Latest report: [docs/calibration-reports/phase-m-correlation.md](calibration-reports/phase-m-correlation.md)

The report does NOT recommend removing metrics. It identifies high-correlation
pairs and "fires alone" cases that inform FUTURE calibration + algorithmic work.

## Adding a new ScoreWeight

Follow all steps or the CI parity test `test_knob_registry_matches_axis_names` will
fail on the missing entry.

1. Add field to `ScoreWeights` (`src/zabbix_automap/contracts/scoring.py`)
2. Add field to `WeightsConfig` (`src/zabbix_automap/config/output.py`)
3. Add axis to `_AXIS_NAMES` and `WeightSearchSpace`
   (`src/zabbix_automap/calibration/contracts.py`)
4. **MANDATORY**: Add `KnobInfo` to `KNOBS`
   (`src/zabbix_automap/observability/knob_registry.py`)
   — the CI parity test catches missing entries here.
5. Update yardstick (`src/zabbix_automap/calibration/cli_glue.py`)
6. Update `pipeline._build_search_args`
7. Optionally add a `_diagnose_*` heuristic in `doctor.py` for the new knob
   so `zabbix-automap doctor` surfaces regressions on it automatically.
