# Phase M2 — metric correlation investigation

**Generated**: from `scripts/scoring-correlation`

## Method

For each calibration knob, the sensitivity sweep produces a per-fixture max |Δ score|.
This vector across canonical fixtures characterises the knob's behaviour. We then
compute pairwise Pearson correlation. High correlation = knobs fire together on
the same fixtures (candidate for redundancy investigation, NOT removal).

**Note**: Pearson correlation on n=7 fixtures is indicative, not conclusive.
Results should be treated as hypotheses to verify visually, not facts.

**Excluded knobs** (safety-net metrics, zero on canonical fixtures):
- `child_overflow_penalty`
- `host_outside_container_penalty`
- `scale_floor_penalty`

## Per-knob impact vectors

Max |Δ score| per fixture when knob perturbed ±50%:

| knob | vt | vt_astar | vt_default | vt_gap | vt_iterative | vt_lane | vt_multivariant |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `crossings` | 275 | 350 | 275 | 0 | 75 | 625 | 200 |
| `host_label_overlap` | 126 | 648 | 126 | 48 | 48 | 615 | 103 |
| `link_label_overlap` | 570 | 7350 | 570 | 0 | 0 | 320 | 0 |
| `icon_label_overlap` | 960 | 18720 | 960 | 0 | 2400 | 10560 | 3840 |
| `container_label_overlap` | 1176 | 15041 | 1176 | 0 | 2118 | 2121 | 5113 |
| `container_border_cross` | 3675 | 3822 | 3675 | 147 | 2646 | 1943 | 5713 |
| `edge_overlap` | 16770 | 154518 | 16770 | 0 | 5694 | 27901 | 109584 |
| `aspect_penalty` | 0 | 19972 | 0 | 0 | 52142 | 179 | 53132 |
| `canvas_growth` | 0 | 0 | 0 | 0 | 159578 | 179 | 2185 |
| `cluster_aspect_penalty` | 442 | 5386 | 442 | 277 | 1261 | 1727 | 4781 |
| `parent_fill_penalty` | 32 | 108 | 32 | 15 | 1280 | 205 | 2228 |

## High-correlation pairs (r ≥ 0.85)

These knob pairs move together across fixtures — they may be measuring related
visual signals. **Not necessarily redundant** — verify by checking 'fires alone' below.

| Knob A | Knob B | Pearson r |
|---|---|---|
| `edge_overlap` | `cluster_aspect_penalty` | 0.970 |
| `link_label_overlap` | `container_label_overlap` | 0.938 |
| `host_label_overlap` | `icon_label_overlap` | 0.929 |
| `container_label_overlap` | `edge_overlap` | 0.925 |
| `aspect_penalty` | `parent_fill_penalty` | 0.912 |
| `icon_label_overlap` | `container_label_overlap` | 0.876 |
| `container_label_overlap` | `cluster_aspect_penalty` | 0.869 |
| `link_label_overlap` | `icon_label_overlap` | 0.852 |

## Uniquely informative knobs (no pair r > 0.3)

All knobs share at least moderate correlation with one other — none stands fully alone.

## 'Fires alone' check

For each high-correlation pair, identify fixtures where ONE fires meaningfully
(>10% of its max impact) but the OTHER doesn't. If such a fixture exists, the knobs
are NOT redundant — both are needed to capture cases where they diverge.

### `edge_overlap` vs `cluster_aspect_penalty` (r=0.970)
- `cluster_aspect_penalty` fires alone on: visual_topology_iterative

### `link_label_overlap` vs `container_label_overlap` (r=0.938)
- `container_label_overlap` fires alone on: visual_topology_iterative, visual_topology_lane, visual_topology_multivariant

### `host_label_overlap` vs `icon_label_overlap` (r=0.929)
- always paired — strong redundancy candidate (verify in future work)

### `container_label_overlap` vs `edge_overlap` (r=0.925)
- `container_label_overlap` fires alone on: visual_topology_iterative

### `aspect_penalty` vs `parent_fill_penalty` (r=0.912)
- `aspect_penalty` fires alone on: visual_topology_astar

### `icon_label_overlap` vs `container_label_overlap` (r=0.876)
- always paired — strong redundancy candidate (verify in future work)

### `container_label_overlap` vs `cluster_aspect_penalty` (r=0.869)
- always paired — strong redundancy candidate (verify in future work)

### `link_label_overlap` vs `icon_label_overlap` (r=0.852)
- `icon_label_overlap` fires alone on: visual_topology_iterative, visual_topology_lane, visual_topology_multivariant

## Recommendations

**This report does NOT recommend removing any metric.** Metrics added across
phases A-L each capture a specific visual symptom; removal needs human review +
visual verification, not just correlation data.

Use this report as INPUT for:
1. **Future calibration**: high-correlated knobs may not need independent search ranges —
   could be tuned together via a derived parameter.
2. **Algorithmic work** (next phase): if two knobs always fire together, the underlying
   layout/routing logic might benefit from a unified treatment.
3. **Documentation**: knobs that 'fire alone' should have especially clear visual symptoms
   in `docs/scoring-knobs.md` since each is uniquely needed.
