# Scoring Knobs Cheatsheet

This file documents all **14 calibration weights** used by `GeometryScorer`. Each weight
is a multiplier applied to a raw metric to produce a score contribution.

> **Three layers, three counts — don't conflate them:**
>
> - **`ScoreWeights`** (`src/zabbix_automap/layout/scoring.py`) has **18 fields**:
>   the 14 multiplier knobs documented below + 4 metric tolerances/thresholds
>   (`canvas_growth_budget`, `canvas_hard_cap`, `edge_overlap_angle_tol_deg`,
>   `edge_overlap_dist_tol_px`) that shape *how* metrics are computed and are not
>   calibrated.
> - **`WeightSearchSpace`** (`src/zabbix_automap/calibration/contracts.py`) has
>   **14 dimensions** — one per multiplier knob — and is what the calibration
>   subsystem (`random` / `grid` / `bayesian`) explores.
> - **`ObjectiveVector`** (`src/zabbix_automap/layout/scoring.py`) has **4 axes**
>   — `link_clarity`, `label_clarity`, `container_respect`, `canvas_fit` — into
>   which the 14 weighted contributions are aggregated. The `total()` of
>   the vector equals the scalar score by construction.

> **Auto-regen note**: To refresh the "Most sensitive fixtures" data, run:
> ```bash
> for f in tests/integration/fixtures/visual_topology*.yaml; do
>     .venv/bin/zabbix-automap sensitivity "$f" --json
> done > /tmp/sens.json
> ```
> Then update the per-knob entries from `/tmp/sens.json`.
> The intent is for this doc to be regenerated periodically; treat the
> "Most sensitive fixtures" line as approximate, not authoritative.

Weights live in `WeightsConfig` (`src/zabbix_automap/config/output.py`) and can be
overridden in config under `output.score_weights`. The registry of all knobs with
their visual symptoms is `src/zabbix_automap/observability/knob_registry.py`.

---

## Readability layer (4 knobs)

These weights drive the `label_clarity` scoring axis. Pre-H1, readability penalties
dominated the score on most fixtures (typically 80-90% of total) due to the bbox-area
overlap approximation. Post-H1 (segment-length-inside-rect semantics), `label_clarity`
contributes 2-38% depending on fixture — `link_clarity` and `canvas_fit` now carry
meaningful weight. They control how harshly the search penalises overlapping text elements.

---

### host_label_overlap

| Field | Value |
|---|---|
| **Default** | 0.5 |
| **Search range** | [0.5, 4.0] |
| **Layer** | readability |
| **Scoring axis** | label_clarity |

**Visual symptom (too low)**: host name labels collide horizontally on dense maps.

**Visual symptom (too high)**: hosts pushed apart with extra vertical or horizontal
space; canvas grows larger than necessary.

**Most sensitive fixtures**: `visual_topology_lane` (label-dense /24 hub with many
VMs), `visual_topology_default` (admin overview, moderate density).

**Calibration history**: default set at 0.5 (Phase E); search range upper bound 4.0
allows aggressive separation on label-dense topologies. H1: metric semantics changed
to segment-length-inside-rect; raw values dropped universally. H4 recalibration will
tune weights to restore pressure.

---


<!-- BEGIN AUTO-GENERATED: host_label_overlap -->
**Sensitivity (auto-generated 2026-05-10)**:
- Most sensitive fixture: `visual_topology` (max |Δ score| = 126, direction +50%)
<!-- END AUTO-GENERATED: host_label_overlap -->

### link_label_overlap

| Field | Value |
|---|---|
| **Default** | 20.0 |
| **Search range** | [1.0, 20.0] |
| **Layer** | readability |
| **Scoring axis** | label_clarity |

**Visual symptom (too low)**: link-speed labels (e.g. "100M in / 50M out") stack on
each other in dense link clusters where many edges converge.

**Visual symptom (too high)**: search routes links around dense areas to avoid label
overlap, which can crowd host name labels instead. A classic cross-penalty regression.

**Most sensitive fixtures**: `visual_topology_default` (admin overview, 3888 px²
overlap baseline), `visual_topology_lane` (dense hub with many link labels).

**Calibration history**: tuned during sub-project 4 routing rebalance; range upper
bound 20.0 is also the default so the search can only reduce it. H1: metric semantics
changed to segment-length-inside-rect; raw values dropped universally. H4 recalibration
follows.

---


<!-- BEGIN AUTO-GENERATED: link_label_overlap -->
**Sensitivity (auto-generated 2026-05-10)**:
- Most sensitive fixture: `visual_topology` (max |Δ score| = 570, direction -50%)
<!-- END AUTO-GENERATED: link_label_overlap -->

### icon_label_overlap

| Field | Value |
|---|---|
| **Default** | 1.0 |
| **Search range** | [1.0, 20.0] |
| **Layer** | readability |
| **Scoring axis** | label_clarity |

**Visual symptom (too low)**: a cloud or gateway icon sits on top of a neighbouring
host's label rectangle.

**Visual symptom (too high)**: icons spread further apart; less compaction in dense
subnets.

**Most sensitive fixtures**: low sensitivity on most fixtures (contributes 0 on
`visual_topology_default`); most relevant on topologies with many gateway/cloud icons
near host labels.

**Calibration history**: set at 1.0 during initial calibration; search range allows
amplification up to 20x if cloud-icon crowding becomes a problem. H1: metric semantics
changed to segment-length-inside-rect; raw values dropped universally. H4 recalibration
follows.

---


<!-- BEGIN AUTO-GENERATED: icon_label_overlap -->
**Sensitivity (auto-generated 2026-05-10)**:
- Most sensitive fixture: `visual_topology_iterative` (max |Δ score| = 2400, direction +50%)
<!-- END AUTO-GENERATED: icon_label_overlap -->

### container_label_overlap

| Field | Value |
|---|---|
| **Default** | 4.3 |
| **Search range** | [1.0, 16.0] |
| **Layer** | readability |
| **Scoring axis** | label_clarity |

**Visual symptom (too low)**: link lines cross container title bars (e.g. the
"Frankfurt" or "Germany" text at the top of a city container).

**Visual symptom (too high)**: links route awkwardly around title bars, introducing
larger gaps above containers and wasting vertical space.

**Most sensitive fixtures**: all fixtures — this is consistently the #1 most
sensitive knob across `visual_topology_default`, `visual_topology_lane`,
`visual_topology_iterative`, and `visual_topology_ultrawide`. A ±50% perturbation
moves total score by 14-49%.

**Calibration history**: original ~1.0; raised to 4.3 during sub-project 3 to fix
title-bar crossing regression; current value is a calibration optimum across the
fixture matrix. G1: confirmed the scoring rect uses height=caps.container_label_px
(~24 px title band only, not full container height) — ensures the metric models
only the rendered title band, not the full container body.
H1: metric semantics changed from bbox approximation (`dx * dy` of clipped segment
bounds) to Liang-Barsky segment-length-inside-rect. Raw values dropped 100-1000x
(e.g. a diagonal through a 2476×24 title band went from ~48000 to ~30 px). Weights
will be recalibrated upward in H4 to restore comparable pressure. Baseline
regenerated.

---


<!-- BEGIN AUTO-GENERATED: container_label_overlap -->
**Sensitivity (auto-generated 2026-05-10)**:
- Most sensitive fixture: `visual_topology_iterative` (max |Δ score| = 2118, direction -50%)
<!-- END AUTO-GENERATED: container_label_overlap -->

## Connectivity layer (3 knobs)

These weights drive the `link_clarity` and `container_respect` axes. They control
penalties for visual clutter from crossing or overlapping edges.

---

### crossings

| Field | Value |
|---|---|
| **Default** | 50.0 |
| **Search range** | [50.0, 1000.0] |
| **Layer** | connectivity |
| **Scoring axis** | link_clarity |

**Visual symptom (too low)**: link lines cross frequently in dense areas — viewers
cannot tell which link connects which hosts.

**Visual symptom (too high)**: layout spreads out widely to avoid every crossing,
wasting canvas area and making sparse topologies look oddly spread out.

**Most sensitive fixtures**: low impact on most default/lane fixtures (contributes
~0.0% of score perturbation); most relevant on dense hub topologies with many
cross-container links.

**Calibration history**: original 1000 → 200 (sub-project 4 routing rebalance) →
50 (Phase E). Current low default reflects that A* routing resolves most crossings
structurally; the weight is a soft nudge, not the primary crossing-reduction mechanism.

---


<!-- BEGIN AUTO-GENERATED: crossings -->
**Sensitivity (auto-generated 2026-05-10)**:
- Most sensitive fixture: `visual_topology` (max |Δ score| = 275, direction +50%)
<!-- END AUTO-GENERATED: crossings -->

### container_border_cross

| Field | Value |
|---|---|
| **Default** | 294.0 |
| **Search range** | [100.0, 2000.0] |
| **Layer** | connectivity |
| **Scoring axis** | container_respect |

**Visual symptom (too low)**: link lines pierce unrelated container borders — a
link from Frankfurt to Moscow passes through the Berlin container box.

**Visual symptom (too high)**: links take long detours around containers, bloating
canvas and sometimes making the topology look disconnected.

**Most sensitive fixtures**: `visual_topology_iterative` (large multi-city topology,
19.4% score change on ±50% perturbation), `visual_topology_ultrawide` (15.0% change).

**Calibration history**: tuned during sub-project 4; value 294 is a calibration
optimum that keeps inter-city links clean without forcing extreme detours.

---


<!-- BEGIN AUTO-GENERATED: container_border_cross -->
**Sensitivity (auto-generated 2026-05-10)**:
- Most sensitive fixture: `visual_topology` (max |Δ score| = 3675, direction -50%)
<!-- END AUTO-GENERATED: container_border_cross -->

### edge_overlap

| Field | Value |
|---|---|
| **Default** | 156.0 |
| **Search range** | [10.0, 200.0] |
| **Layer** | connectivity |
| **Scoring axis** | link_clarity |

**Visual symptom (too low)**: two or more links lay directly on top of each other
in parallel — viewers cannot see that there are multiple connections.

**Visual symptom (too high)**: links are forced apart aggressively even when the
overlap was minor; link curves become pronounced.

**Most sensitive fixtures**: `visual_topology_lane` (13.1% score change, winner
change on -50%), `visual_topology_default` (4.5% change on admin overview).

**Calibration history**: tuned during sub-project 4 routing rebalance; upper bound
200 is close to the default, so the search has limited upward headroom — intentional
to prevent over-separation.

---


<!-- BEGIN AUTO-GENERATED: edge_overlap -->
**Sensitivity (auto-generated 2026-05-10)**:
- Most sensitive fixture: `visual_topology` (max |Δ score| = 16770, direction -50%)
<!-- END AUTO-GENERATED: edge_overlap -->

## Structure layer (7 knobs)

These weights drive the `canvas_fit` and `container_respect` axes. They control the
global shape of the layout: how well it fills the target canvas, whether containers are
square, whether there are dead zones, and whether the layout is readable at the chosen
icon scale.

---

### aspect_penalty

| Field | Value |
|---|---|
| **Default** | 220000.0 |
| **Search range** | [10000.0, 400000.0] |
| **Layer** | structure |
| **Scoring axis** | canvas_fit |

**Visual symptom (too low)**: layout aspect ratio doesn't match the target canvas —
e.g. a tall narrow topology rendered on a widescreen canvas, leaving large empty
columns. This was the Phase E single-column regression.

**Visual symptom (too high)**: layout fits the canvas but loses readability — icons
become cramped or container proportions look unnaturally stretched.

**Most sensitive fixtures**: `visual_topology_ultrawide` (26.1% change on -50%),
`visual_topology_iterative` (23.7% change, winner change on ±50%). Low sensitivity on
`visual_topology_default` because that fixture's aspect already matches well.

**Calibration history**: added in Phase E to fix the single-column regression; tuned
to 220000 as a calibration optimum balancing fill efficiency vs. readability.

---


<!-- BEGIN AUTO-GENERATED: aspect_penalty -->
**Sensitivity (auto-generated 2026-05-10)**:
- Most sensitive fixture: `visual_topology_iterative` (max |Δ score| = 52142, direction +50%)
<!-- END AUTO-GENERATED: aspect_penalty -->

### canvas_growth

| Field | Value |
|---|---|
| **Default** | 1000.0 |
| **Search range** | [1000.0, 10000.0] |
| **Layer** | structure |
| **Scoring axis** | canvas_fit |

**Visual symptom (too low)**: canvas inflates beyond the target size
(`canvas_growth_ratio > 1.0`) — the map output is larger than configured.

**Visual symptom (too high)**: layout is artificially compressed into the target
canvas at the cost of label or icon overlap.

**Most sensitive fixtures**: very low sensitivity across all fixtures (< 0.1%
perturbation impact). The raw `canvas_growth_ratio` metric is small when routing
works well, so this weight is mostly a backstop.

**Calibration history**: set at 1000 throughout; lower bound = default so the search
can only increase it.

---


<!-- BEGIN AUTO-GENERATED: canvas_growth -->
**Sensitivity (auto-generated 2026-05-10)**:
- Most sensitive fixture: `visual_topology_iterative` (max |Δ score| = 159578, direction -50%)
<!-- END AUTO-GENERATED: canvas_growth -->

### cluster_aspect_penalty

| Field | Value |
|---|---|
| **Default** | 990.0 |
| **Search range** | [10.0, 1000.0] |
| **Layer** | structure |
| **Scoring axis** | canvas_fit |

**Visual symptom (too low)**: sub-containers (individual city or VM subnet blocks)
come out very wide or very tall (extreme aspect ratios) rather than roughly square.

**Visual symptom (too high)**: every sub-container is forced toward a square; the
search ignores natural content fit (e.g. a subnet with 8 VMs in a row looks odd
when compressed to a square).

**Most sensitive fixtures**: `visual_topology_iterative` and `visual_topology_ultrawide`
(~19% and 15% score change respectively on ±50%).

**Calibration history**: introduced in sub-project 5 (Phase F adaptive heuristics)
to address sub-container shape variance; tuned to 990 to make the search prefer
near-square blocks but still allow natural rectangular packing.

---


<!-- BEGIN AUTO-GENERATED: cluster_aspect_penalty -->
**Sensitivity (auto-generated 2026-05-10)**:
- Most sensitive fixture: `visual_topology_iterative` (max |Δ score| = 1261, direction +50%)
<!-- END AUTO-GENERATED: cluster_aspect_penalty -->

### parent_fill_penalty

| Field | Value |
|---|---|
| **Default** | 10.0 |
| **Search range** | [10.0, 1000.0] |
| **Layer** | structure |
| **Scoring axis** | canvas_fit |

**Visual symptom (too low)**: big dead zones inside containers — a city container
is half-empty with hosts clustered in one corner. This was the Phase E iterative
regression.

**Visual symptom (too high)**: children are compressed together inside the parent;
when combined with a low `aspect_penalty`, this can degenerate into a single-column
layout where every container is a tall thin stack.

**Most sensitive fixtures**: `visual_topology_iterative` (~19% change on ±50%),
`visual_topology_ultrawide` (~15%).

**Calibration history**: added in Phase E to fix the iterative regression (dead zones);
default 10 is intentionally low — structural fill is secondary to readability.

---


<!-- BEGIN AUTO-GENERATED: parent_fill_penalty -->
**Sensitivity (auto-generated 2026-05-10)**:
- Most sensitive fixture: `visual_topology_iterative` (max |Δ score| = 1280, direction +50%)
<!-- END AUTO-GENERATED: parent_fill_penalty -->

### child_overflow_penalty

| Field | Value |
|---|---|
| **Default** | 100.0 |
| **Search range** | [10.0, 10000.0] |
| **Layer** | structure |
| **Scoring axis** | container_respect |

**Visual symptom (too low)**: child containers extend beyond their direct parent's
bounding box — e.g. the `SPb` city container sticks out 16 px past the `Russia`
country container's right edge.

**Visual symptom (too high)**: search rejects layouts that have even 1 px of
containment slack, which can prevent valid tight-packing configurations.

**Doctor behaviour**: fires ERROR when the raw metric is non-zero. This is a layout
geometry bug, not a calibration issue — investigating geometry accounting in
`adaptive.py` is the correct next step.

**Most sensitive fixtures**: fires when city containers overflow country bounds;
discovered in `visual_topology_default` admin-overview (Phase G2 investigation).

**Calibration history**: added in Phase G2 to make containment overflow visible to
the scoring system. Default 100 gives 100 px² overflow ≈ score 10 000 (conservative;
calibration in G6 will tune this).

---


<!-- BEGIN AUTO-GENERATED: child_overflow_penalty -->
**Sensitivity (auto-generated 2026-05-10)**:
- Most sensitive fixture: `visual_topology_iterative` (max |Δ score| = 1239, direction -50%)
<!-- END AUTO-GENERATED: child_overflow_penalty -->

### host_outside_container_penalty

| Field | Value |
|---|---|
| **Default** | 50000.0 |
| **Search range** | [1000.0, 200000.0] |
| **Layer** | structure |
| **Scoring axis** | container_respect |

**Visual symptom (too low)**: host or cloud elements are rendered outside any
container bounding box — e.g. Internet cloud icons placed past the city right edge
appear floating in empty canvas space.

**Visual symptom (too high)**: search rejects valid right-edge cloud placements that
sit at the boundary of their container; may force Internet clouds too far inward,
causing them to overlap with hosts.

**Doctor behaviour**: fires ERROR when the raw metric is non-zero. This indicates
Internet/localnet clouds or waypoints were placed outside the city container geometry.
Check `geometry_hint` right-edge placements.

**Most sensitive fixtures**: fires on admin-overview maps with Internet edge clouds;
discovered in `visual_topology_default` (6 clouds outside containers, Phase G2).

**Calibration history**: added in Phase G2. Default 50 000 ≈ "one host outside costs
half a typical link_clarity term" — notable but not catastrophic. Calibration in G6
will determine the production optimum.

---

---


<!-- BEGIN AUTO-GENERATED: host_outside_container_penalty -->
**Sensitivity (auto-generated 2026-05-10)**:
- Most sensitive fixture: `visual_topology_iterative` (max |Δ score| = 1239, direction -50%)
<!-- END AUTO-GENERATED: host_outside_container_penalty -->

### scale_floor_penalty

| Field | Value |
|---|---|
| **Default** | 2000000.0 |
| **Search range** | [100000.0, 5000000.0] |
| **Layer** | structure |
| **Scoring axis** | canvas_fit |

**Visual symptom (too low)**: layouts where the computed scale is below 0.5 (icons
overlap their padding — map is unreadable) are chosen as the search winner without any
alarm, and doctor does not surface the issue.

**Visual symptom (too high)**: search may reject valid layouts that require a slightly
smaller scale to fit content (scale 0.45–0.50 range), even when the map is visually
acceptable.

**Doctor behaviour**: fires ERROR when `scale_below_floor > 0` (i.e. the winner layout
has scale < 0.5). The error summary infers the approximate scale from
`0.5 - raw_metric`. The **suggested action always points at the root cause** (canvas
too small for the topology) rather than at this knob:
- Increase canvas dimensions (`output.layout_search.canvas.width` / `.height`).
- Set `canvas_strategy='fit_to_content'` in the per-scope override.
- Reduce topology scope (split into per-client maps instead of admin overview).

**Important**: bumping this knob does NOT fix root cause — it only amplifies the alarm
signal. Increasing the knob makes the penalty more visible in the score breakdown but
doesn't change the map appearance at all.

**Most sensitive fixtures**: `visual_topology.yaml` test-client map (1920×1080 canvas,
topology that requires ~1168×4600 — scale settles at ~0.23 without canvas resize).

**Calibration history**: added Phase G5 as a "diagnostic alarm" knob. Default 2M
makes the metric visible (contribution ~540K on test-client) but stays below the
canvas_hard_cap threshold so the search still produces a winner to inspect.

---


<!-- BEGIN AUTO-GENERATED: scale_floor_penalty -->
**Sensitivity (auto-generated 2026-05-10)**:
- Most sensitive fixture: `visual_topology` (max |Δ score| = 21436, direction -50%)
<!-- END AUTO-GENERATED: scale_floor_penalty -->

## Quick reference table

| Knob | Layer | Default | Range | Scoring axis |
|---|---|---|---|---|
| host_label_overlap | readability | 0.5 | [0.5, 4.0] | label_clarity |
| link_label_overlap | readability | 20.0 | [1.0, 20.0] | label_clarity |
| icon_label_overlap | readability | 1.0 | [1.0, 20.0] | label_clarity |
| container_label_overlap | readability | 4.3 | [1.0, 16.0] | label_clarity |
| crossings | connectivity | 50.0 | [50.0, 1000.0] | link_clarity |
| container_border_cross | connectivity | 294.0 | [100.0, 2000.0] | container_respect |
| edge_overlap | connectivity | 156.0 | [10.0, 200.0] | link_clarity |
| aspect_penalty | structure | 220000.0 | [10000.0, 400000.0] | canvas_fit |
| canvas_growth | structure | 1000.0 | [1000.0, 10000.0] | canvas_fit |
| cluster_aspect_penalty | structure | 990.0 | [10.0, 1000.0] | canvas_fit |
| parent_fill_penalty | structure | 10.0 | [10.0, 1000.0] | canvas_fit |
| child_overflow_penalty | structure | 100.0 | [10.0, 10000.0] | container_respect |
| host_outside_container_penalty | structure | 50000.0 | [1000.0, 200000.0] | container_respect |
| scale_floor_penalty | structure | 2000000.0 | [100000.0, 5000000.0] | canvas_fit |
