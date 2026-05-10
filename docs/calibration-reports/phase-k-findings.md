# Phase K1 Calibration Findings

**Date:** 2026-05-10
**Strategy:** Bayesian, budget=80
**Outcome:** RETAINED (defaults not adopted)

## Summary

Phase J3 calibration hit 5/14 search bounds, indicating the optimizer was
clamped. K1 widened all bounds and re-ran with budget=80. The wider space
did not yield a better objective — the top candidate scored **9.2141** vs
the J3 baseline of **9.328** (a -1.2% regression). Defaults were retained.

Additionally, the new run hit bounds on 7 axes (vs 5 in J3), suggesting the
Bayesian optimizer is struggling to find a coherent basin of attraction in
the wider space and is exploring degenerate corners.

## Bug Fixed

`aspect_penalty` search bound was `[10000, 200000]` but the actual default
is `220000` — the calibrator could never reach (let alone improve on) the
existing default. New bound is `[10000, 500000]`. This fix is committed
regardless of adoption.

## Calibration Results

| Knob | Default | Best | Δ% | At bound? |
|---|---|---|---|---|
| crossings | 50 | 976 | +1852% | |
| host_label_overlap | 0.5 | 1.256 | +151% | |
| aspect_penalty | 220000 | 383400 | +74% | |
| canvas_growth | 1000 | 627 | -37% | MIN |
| edge_overlap | 156 | 142 | -9% | |
| container_label_overlap | 4.3 | 1.718 | -60% | MIN |
| container_border_cross | 294 | 4492 | +1428% | |
| cluster_aspect_penalty | 990 | 0.1 | -100% | MIN |
| icon_label_overlap | 1 | 0.1 | -90% | MIN |
| parent_fill_penalty | 10 | 5000 | +49900% | MAX |
| link_label_overlap | 20 | 0.21 | -99% | MIN |
| child_overflow_penalty | 100 | 100 | 0% | MIN |
| host_outside_container_penalty | 50000 | 50000 | 0% | |
| scale_floor_penalty | 2000000 | 2000000 | 0% | |

## Adoption Criteria

All three criteria must pass:
1. **Objective improvement > 0%**: FAILED — 9.2141 < 9.328 (J3 baseline), regression of -1.2%
2. **Improvement > 5%**: FAILED
3. **≤2 weights at new bounds**: FAILED — 7 weights at bounds (canvas_growth,
   container_label_overlap, cluster_aspect_penalty, icon_label_overlap,
   parent_fill_penalty, link_label_overlap, child_overflow_penalty)

## Analysis

The optimizer is finding degenerate optima in the wider space:

- **parent_fill_penalty** shot to MAX (5000 vs default 10) — the penalty
  now dominates the objective, overriding the useful aspect_penalty signal.
- **link_label_overlap** and **cluster_aspect_penalty** collapsed to near-zero
  — likely because the optimizer found that zeroing these terms allows other
  terms to win in isolation.
- **container_border_cross** jumped 14× — compensating for zeroed penalties
  on other dimensions.

These pathologies indicate the search space is too broad for the Bayesian
optimizer to navigate effectively with 80 iterations. The optimizer explores
extreme corners and finds local minima rather than the global optimum.

## Recommendations

1. **Narrow the bounds more surgically.** Rather than widening all bounds,
   only widen the 5 that hit bounds in J3 (crossings, host_label_overlap,
   container_label_overlap, edge_overlap, cluster_aspect_penalty) and keep
   the rest near J3 bounds.
2. **Increase budget to 200+** if using the wider space — Bayesian optimization
   needs O(n²) iterations to adequately cover n-dimensional space.
3. **Add penalty floor constraints** — prevent degenerate solutions by requiring
   that certain weights (link_label_overlap, cluster_aspect_penalty) remain
   above a fraction of their proven defaults.
4. **Consider multi-start Bayesian** to avoid getting trapped in basin boundaries.

## Files

- Raw output: `docs/calibration-reports/phase-k-recalibration.json`
- Search space widening committed: `src/zabbix_automap/calibration/default_space.yaml`
  and matching `WeightSearchSpace` defaults in `contracts.py`
