# Phase J3 calibration findings

**Date**: 2026-05-10  
**Branch**: feat/phase-j-routing-and-recal (post J1+J2)  
**Strategy**: skopt Bayesian, budget=60, fixtures=tests/integration/fixtures  
**Best objective**: 9.328 (vs current defaults — see notes below)  
**Decision**: **Defaults retained**. Search inconclusive — 5/14 weights hit `WeightSearchSpace` bounds, suggesting the optimizer wanted to extrapolate beyond the calibrated range.

## Top candidate's weights vs current defaults

| Knob | Default | Top candidate | Δ% | Bound hit |
|---|---|---|---|---|
| `crossings` | 50 | **1000** | +1900% | ⚠ MAX |
| `host_label_overlap` | 0.5 | **4.0** | +700% | ⚠ MAX |
| `link_label_overlap` | 20 | 20 | 0 | — |
| `aspect_penalty` | 220 000 | 97 939 | -55% | within range |
| `canvas_growth` | 1000 | 1000 | 0 | — |
| `edge_overlap` | 156 | **10** | -94% | ⚠ MIN |
| `container_label_overlap` | 4.3 | **16** | +272% | ⚠ MAX |
| `container_border_cross` | 294 | 1135 | +286% | within range |
| `cluster_aspect_penalty` | 990 | **10** | -99% | ⚠ MIN |
| `icon_label_overlap` | 1 | 1 | 0 | — |
| `parent_fill_penalty` | 10 | 650 | +6400% | within range |
| `child_overflow_penalty` | 100 | 100 | 0 | — |
| `host_outside_container_penalty` | 50 000 | 50 000 | 0 | — |
| `scale_floor_penalty` | 2 000 000 | 2 000 000 | 0 | — |

## Why defer adoption

5 weights hit bounds (`crossings`, `host_label_overlap`, `container_label_overlap` → MAX; `edge_overlap`, `cluster_aspect_penalty` → MIN). The optimizer wanted to push further. Adopting these would shift the solution toward the bound corners — a strong signal that **the search space itself needs widening** before any re-tuning is meaningful.

Three options for future iteration (Phase K+):

1. **Widen `WeightSearchSpace`** (e.g. let `crossings` grow to 5000, `cluster_aspect` shrink to 0.1) and re-run calibration.
2. **Add fixture coverage** so the optimizer has more signal — current 8 fixtures may not exercise the bound-pushing behaviour fully.
3. **Investigate dimensionality**: perhaps some metrics measure overlapping things and one weight could go to zero without quality loss.

## Why current defaults still work

Per Phase H1 verification, all axes already share signal:
- visual_topology admin-overview: link_clarity 4.3%, label_clarity 38.1%, container_respect 50.3%, canvas_fit 7.3%
- No axis dominates >70% on healthy fixtures.

The calibration output represents an OPTIMIZATION at search bounds, not a definitive better default. Until the search space is widened, current defaults are pareto-comparable to the bound-clamped candidate.

## Reproducing this run

```bash
.venv/bin/zabbix-automap calibrate \
  --strategy bayesian \
  --budget 60 \
  --output docs/calibration-reports/phase-j-recalibration.json
```

Full per-iteration history is in `phase-j-recalibration.json`.
