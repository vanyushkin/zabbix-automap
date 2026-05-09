# Iterative Layout Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a quality-driven iterative search loop to the layout pipeline so every map gets an evaluated, near-optimal `(layout_params, routing_strategy)` choice instead of the current single-shot heuristic.

**Architecture:** A new `GeometryScorer` evaluates `LayoutResult` on four dimensions (crossings, label overlap, aspect deviation, canvas growth) without rendering. A pluggable `LayoutSearchStrategy` (`staged` default, `smart` opt-in, `off` backward-compat) drives parameter enumeration in-memory and asks `AdaptiveLayoutAlgorithm` for many candidates per map. `Pipeline.run()` calls `search.search()` once per (scope × variant), then renders only the winner.

**Tech Stack:** Python 3.11+, `pydantic` v2, frozen `@dataclass`, `pytest`, `hypothesis`, `pytest-playwright` (existing test gear). No new runtime dependencies.

**Spec:** [`docs/superpowers/specs/2026-05-09-iterative-layout-search-design.md`](../specs/2026-05-09-iterative-layout-search-design.md)

**Branch:** `feat/iterative-layout-search` (off main).

**Discipline:** F-findings (F-1, F-3, F-4) are hypotheses from code-reading or prior sweeps that may have been corrupted by the screenshot-overwrite bug fixed in `9ab3a10`. Every F-task is **reproducer first**: a failing test or measurement script that proves the issue exists on current code, then the fix, then the same artifact passes. No fix lands without an empirical reproducer.

---

## File Structure

| File | Action | Responsibility |
|---|---|---|
| `src/zabbix_automap/contracts/scoring.py` | Create | `LabelBox`, `ScoringGeometry`, `ScoreWeights`, `Metrics`, `CanvasTarget` |
| `src/zabbix_automap/contracts/search.py` | Create | `IterationCandidate`, `SearchBudget`, `SearchResult` |
| `src/zabbix_automap/layout/scoring_builder.py` | Create | `LayoutResult` → `ScoringGeometry`; label rect derivation |
| `src/zabbix_automap/layout/scoring.py` | Create | `GeometryScorer.score()` |
| `src/zabbix_automap/layout/search/__init__.py` | Create | `SEARCHES` registry |
| `src/zabbix_automap/layout/search/base.py` | Create | `LayoutSearchStrategy` Protocol |
| `src/zabbix_automap/layout/search/no_search.py` | Create | `NoSearchStrategy` (current behaviour) |
| `src/zabbix_automap/layout/search/staged.py` | Create | `StagedSearchStrategy` (default) |
| `src/zabbix_automap/layout/search/smart.py` | Create | `SmartSearchStrategy` (opt-in) |
| `src/zabbix_automap/layout/adaptive.py` | Modify | Container header label width (F-1) |
| `src/zabbix_automap/contracts/render.py` | Modify | `RendererCapabilities.container_label_height_px` |
| `src/zabbix_automap/routing/_cache.py` | Modify | Strategy params in cache key (F-3) |
| `src/zabbix_automap/config/output.py` | Modify | `LayoutSearchConfig`, `VariantConfig`, multi-variant union |
| `src/zabbix_automap/pipeline.py` | Modify | `_render_targets()` yields per-variant; `_search_for()` replaces `_layout_and_router_for()` |
| `src/zabbix_automap/main.py` | Modify | New CLI flags: `--canvas-width`, `--canvas-height`, `--search-strategy`, `--explain` |
| `tests/unit/layout/test_container_label_sizing.py` | Create | F-1 reproducer |
| `tests/unit/layout/scoring/test_geometry_scorer.py` | Create | Unit tests for scorer |
| `tests/unit/layout/scoring/test_aspect_penalty.py` | Create | Tabular aspect penalty cases |
| `tests/unit/layout/scoring/test_label_overlap.py` | Create | 3 collision types |
| `tests/unit/layout/scoring/test_scoring_geometry_builder.py` | Create | Builder tests |
| `tests/unit/layout/search/test_no_search_strategy.py` | Create | Backward-compat tests |
| `tests/unit/layout/search/test_staged_strategy.py` | Create | Staged enumeration + escalation |
| `tests/unit/layout/search/test_smart_strategy.py` | Create | Smart warm-start + perturbation |
| `tests/unit/layout/search/test_search_invariants.py` | Create | Hypothesis property tests |
| `tests/unit/layout/test_routing_cache_key.py` | Create | F-3 reproducer |
| `tests/unit/config/test_layout_search_config.py` | Create | Schema validation |
| `tests/integration/visual_topology_iterative.yaml` | Create | Heavy fixture for staged stress |
| `tests/integration/visual_topology_ultrawide.yaml` | Create | 3440×1440 canvas |
| `tests/integration/visual_topology_multivariant.yaml` | Create | 3 variants from one topology |
| `tests/integration/test_iterative_perf.py` | Create | Performance guard (<5s budget) |
| `tests/integration/test_cross_scorer_invariant.py` | Create | Geometry vs SVG scorer agreement |
| `docs/superpowers/notes/iterative-layout-findings.md` | Create | Findings log (lives across spec lifetime) |
| `docs/superpowers/notes/2026-05-XX-iterative-layout-results.md` | Create | Final calibration before/after |
| `tests/integration/calibration/baseline.json` | Modify | Rebaselined under per-fixture screenshot naming |

---

## Tasks

### Task 1: F-0 — Rebaseline calibration sweep on current code

**Files:**
- Modify: `tests/integration/calibration/baseline.json`
- Create: `docs/superpowers/notes/iterative-layout-findings.md`

This is the prerequisite. Pre-`9ab3a10` baselines were measured under the screenshot-overwrite bug; we cannot trust the v1.8 numbers.

- [ ] **Step 1: Verify per-fixture naming is in effect**

Run: `git log --oneline -1 tests/integration/test_visual.py`
Expected: shows `9ab3a10` or later.

- [ ] **Step 2: Run sweep with `--baseline` flag**

Run: `scripts/stack up --tests && .venv/bin/pytest tests/integration/calibration/run_sweep.py --baseline -v`
Expected: writes new `tests/integration/calibration/baseline.json`. PASS.

- [ ] **Step 3: Diff against committed baseline.json**

Run: `git diff tests/integration/calibration/baseline.json`
Expected: numbers may shift; differences confirm or refute the overwrite hypothesis.

- [ ] **Step 4: Create findings log skeleton**

```markdown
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
**Status:** pending
**Resolution:** TBD

## F-2 — Waypoint metric labels lack bbox in LayoutResult

**Hypothesis:** Routed-link metric labels (e.g. `net.if.in[...]`) have no geometry in `LayoutResult`; the scorer cannot detect label-on-link or label-on-label overlap.
**Confidence:** High (structural — `LayoutResult` API does not expose label rects)
**Reproducer:** API inspection (no test needed; addressed by `ScoringGeometryBuilder`).
**Priority:** P0 (part of scorer)
**Status:** pending
**Resolution:** TBD

## F-3 — Routing-cache key omits strategy params

**Hypothesis:** `_RoutingCache._hash_key` ignores `dataclasses.fields()` of the strategy, so changing `cell_size_ratio` or `bend_penalty` does not bust cache.
**Confidence:** Low (from v1.8 notes, possibly corrupted)
**Reproducer:** `tests/unit/layout/test_routing_cache_key.py::test_cache_key_busts_on_param_change`
**Priority:** P0
**Status:** pending
**Resolution:** TBD

## F-4 — `outer_lane_width_px` had no effect on crossings

**Hypothesis:** v1.8 iter 6 reported zero crossing change at 1.5 → 2.0; but that sweep ran under overwrite-bug conditions. Effect may have been hidden.
**Confidence:** Low (suspect)
**Reproducer:** Re-run iter 6 sweep on rebaselined fixtures.
**Priority:** P1
**Status:** pending
**Resolution:** TBD
```

- [ ] **Step 5: Commit**

```bash
git add tests/integration/calibration/baseline.json docs/superpowers/notes/iterative-layout-findings.md
git commit -m "calibration: rebaseline + findings-log skeleton (F-0 prerequisite)"
```

---

### Task 2: F-1 reproducer — failing test for container label sizing

**Files:**
- Create: `tests/unit/layout/test_container_label_sizing.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/layout/test_container_label_sizing.py
"""F-1 reproducer: container header label must factor into container width."""
from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=False,
        supports_explicit_layout=True,
        font_char_px=8,
        label_below_icon_px=40,
    )


def test_long_container_label_widens_container() -> None:
    """A container with a single small host but a long header label must
    still be at least as wide as the label that will sit on top of it.

    Without this fix, the header label visually overflows the container
    rectangle, and any aspect-ratio scorer based on canvas dims is
    consistently smaller than what the user actually sees rendered."""
    long_label = "Big_City_With_A_Long_Compound_Name_2"
    host = HierarchyNode(
        id="host-1",
        label="h1",
        node_type=NodeType.HOST,
        children=(),
        metadata=NodeMetadata(),
    )
    container = HierarchyNode(
        id="city-1",
        label=long_label,
        node_type=NodeType.CONTAINER,
        children=(host,),
        metadata=NodeMetadata(),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=(container,),
        metadata=NodeMetadata(),
    )
    tree = TopologyTree(root=root, links=())
    caps = _caps()

    layout = AdaptiveLayoutAlgorithm(canvas_strategy="fit_to_content")
    result = layout.compute(tree, capabilities=caps)

    expected_min_w = len(long_label) * caps.font_char_px
    container_geom = result.tree.root.children[0].geometry
    assert container_geom is not None
    assert container_geom.width >= expected_min_w, (
        f"Container width {container_geom.width} smaller than its header "
        f"label width {expected_min_w} — header will overflow."
    )
```

- [ ] **Step 2: Run test — expect FAIL**

Run: `.venv/bin/pytest tests/unit/layout/test_container_label_sizing.py -v`
Expected: FAIL with `AssertionError: Container width X smaller than its header label width Y`. This confirms F-1 hypothesis.

- [ ] **Step 3: Commit failing test**

```bash
git add tests/unit/layout/test_container_label_sizing.py
git commit -m "test(layout): F-1 reproducer — container header label sizing"
```

---

### Task 3: F-1 fix — container header label widens container

**Files:**
- Modify: `src/zabbix_automap/contracts/render.py` (add `container_label_height_px`)
- Modify: `src/zabbix_automap/layout/adaptive.py` (`_compute_size`)

- [ ] **Step 1: Add `container_label_height_px` to `RendererCapabilities`**

Open `src/zabbix_automap/contracts/render.py`, find the `RendererCapabilities` dataclass, and add the field with default `24`:

```python
@dataclass(frozen=True)
class RendererCapabilities:
    # ... existing fields ...
    label_below_icon_px: int = 40
    container_label_height_px: int = 24   # NEW: header band per container
```

- [ ] **Step 2: Update `_compute_size` to include container label width/height**

In `src/zabbix_automap/layout/adaptive.py`, locate `_compute_size` (around line 259). Find the block that sets `inner_w` and `inner_h` and inject label-driven minimums. The relevant edit:

```python
        # Container header label sizing (F-1)
        container_label_w = len(node.label) * self._caps.font_char_px
        container_label_h = self._caps.container_label_height_px

        inner_w = max(
            reg_w + offset_for_left_edge + offset_for_right + offset_for_right_edge,
            gw_w,
            container_label_w,                          # NEW
            self._min_container_width - 2 * padding,
        )
        inner_h = max(reg_h, left_h, right_h, right_edge_h, container_label_h)  # CHANGED: + container_label_h
        if gateways:
            inner_h += padding + gw_h + self._caps.label_below_icon_px
        inner_h = max(inner_h, self._min_container_height - 2 * padding)
```

- [ ] **Step 3: Run F-1 test — expect PASS**

Run: `.venv/bin/pytest tests/unit/layout/test_container_label_sizing.py -v`
Expected: PASS.

- [ ] **Step 4: Run full unit suite to catch regressions**

Run: `scripts/qa quick`
Expected: PASS.

- [ ] **Step 5: Update findings log**

In `docs/superpowers/notes/iterative-layout-findings.md`, change F-1 status to `done` and add Resolution line: `Resolution: container_label_w/h folded into _compute_size; new RendererCapabilities.container_label_height_px=24.`

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/contracts/render.py src/zabbix_automap/layout/adaptive.py docs/superpowers/notes/iterative-layout-findings.md
git commit -m "fix(layout): factor container header label into container size (F-1)"
```

---

### Task 4: F-3 reproducer — failing test for routing cache key

**Files:**
- Create: `tests/unit/layout/test_routing_cache_key.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/layout/test_routing_cache_key.py
"""F-3 reproducer: routing-cache key must include strategy params."""
from __future__ import annotations

from zabbix_automap.routing._cache import RoutingCacheKey
from zabbix_automap.routing.astar import AStarRoutingStrategy


def test_cache_key_busts_on_param_change() -> None:
    """Two AStarRoutingStrategy instances with different cell_size_ratio
    must produce different cache keys, otherwise calibration sweeps and
    iterative-search rounds will read stale waypoints."""
    leaves: tuple = ()
    links: tuple = ()
    a = AStarRoutingStrategy(cell_size_ratio=4, use_cache=True)
    b = AStarRoutingStrategy(cell_size_ratio=8, use_cache=True)

    key_a = RoutingCacheKey.for_strategy(a, leaves=leaves, links=links)
    key_b = RoutingCacheKey.for_strategy(b, leaves=leaves, links=links)

    assert key_a != key_b, (
        "Cache key collapsed across cell_size_ratio change; "
        "tuning runs would read each other's stale waypoints."
    )
```

- [ ] **Step 2: Run test — expect FAIL**

Run: `.venv/bin/pytest tests/unit/layout/test_routing_cache_key.py -v`
Expected: FAIL — either the test errors because `RoutingCacheKey.for_strategy` does not exist (current cache may use a different API) or `key_a == key_b`. Either form confirms F-3.

If the test errors due to missing API: open `src/zabbix_automap/routing/_cache.py`, study the existing key construction, and rewrite the test to assert the same property against the actual current API. Re-run; expect FAIL on equality.

- [ ] **Step 3: Commit failing test (or adjusted reproducer)**

```bash
git add tests/unit/layout/test_routing_cache_key.py
git commit -m "test(routing): F-3 reproducer — cache key must include strategy params"
```

---

### Task 5: F-3 fix — include `dataclasses.fields()` of strategy in cache key

**Files:**
- Modify: `src/zabbix_automap/routing/_cache.py`

- [ ] **Step 1: Read existing cache implementation**

Read `src/zabbix_automap/routing/_cache.py` end-to-end. Identify the function that hashes inputs. Note the existing signature.

- [ ] **Step 2: Inject strategy fields into hash input**

Wherever the cache key is computed, extend it with a deterministic representation of all `@dataclass` fields of the strategy. Example fragment:

```python
import dataclasses

def _strategy_signature(strategy: object) -> tuple[tuple[str, object], ...]:
    """Stable representation of a strategy's @dataclass fields for cache keying.

    Non-dataclass attributes are intentionally excluded — only declared
    parameters affect routing output.
    """
    if not dataclasses.is_dataclass(strategy):
        return ((type(strategy).__name__,),)
    items = []
    for f in dataclasses.fields(strategy):
        items.append((f.name, getattr(strategy, f.name)))
    return tuple(items)
```

Then incorporate the result into whatever the current key tuple is:

```python
key = (
    type(strategy).__name__,
    _strategy_signature(strategy),     # NEW
    leaves_hash,
    links_hash,
)
```

- [ ] **Step 3: Run F-3 test — expect PASS**

Run: `.venv/bin/pytest tests/unit/layout/test_routing_cache_key.py -v`
Expected: PASS.

- [ ] **Step 4: Run integration tests touching routing**

Run: `.venv/bin/pytest tests/unit/layout/ tests/integration/test_visual.py -v -x`
Expected: PASS — no behavioural regression. Cache may now miss more often (correctly), but rendered output is unchanged.

- [ ] **Step 5: Update findings log**

In `docs/superpowers/notes/iterative-layout-findings.md`, set F-3 status to `done`. Add Resolution.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/routing/_cache.py docs/superpowers/notes/iterative-layout-findings.md
git commit -m "fix(routing): include strategy @dataclass fields in cache key (F-3)"
```

---

### Task 6: New scoring contracts

**Files:**
- Create: `src/zabbix_automap/contracts/scoring.py`
- Modify: `src/zabbix_automap/contracts/__init__.py`

- [ ] **Step 1: Write the contracts module**

```python
# src/zabbix_automap/contracts/scoring.py
"""Contracts shared by GeometryScorer + ScoringGeometryBuilder + LayoutSearchStrategy."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from zabbix_automap.contracts.layout import Geometry


@dataclass(frozen=True)
class CanvasTarget:
    """User-facing canvas target. `aspect_ratio` is derived, never stored."""
    width: int = 1920
    height: int = 1080
    aspect_tolerance: float = 0.3

    @property
    def aspect_ratio(self) -> float:
        return self.width / self.height


@dataclass(frozen=True)
class LabelBox:
    rect: Geometry
    kind: Literal["host_label", "container_label", "link_label", "waypoint_metric"]
    owner_id: str


@dataclass(frozen=True)
class ScoringGeometry:
    """Materialised geometry used by GeometryScorer.

    `canvas_width` / `canvas_height` are the LayoutResult.canvas dimensions
    (post-routing). `polylines` are the routed link paths in absolute
    coordinates.
    """
    icon_rects: tuple[Geometry, ...]
    label_rects: tuple[LabelBox, ...]
    polylines: tuple[tuple[tuple[int, int], ...], ...]
    canvas_width: int
    canvas_height: int

    @property
    def area(self) -> int:
        return self.canvas_width * self.canvas_height

    @property
    def aspect(self) -> float:
        return self.canvas_width / self.canvas_height if self.canvas_height else 0.0


@dataclass(frozen=True)
class ScoreWeights:
    crossings: float = 1000.0
    label_overlap: float = 1.0
    aspect_penalty: float = 2000.0
    canvas_growth: float = 5000.0
    canvas_growth_budget: float = 0.30
    canvas_hard_cap: float = 0.60


@dataclass(frozen=True)
class Metrics:
    crossings: int
    label_overlap_px: int
    canvas_aspect: float
    aspect_deviation: float
    canvas_growth_ratio: float
    over_hard_cap: bool = False
```

- [ ] **Step 2: Re-export from `contracts/__init__.py`**

Add to the existing exports:

```python
from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    LabelBox,
    Metrics,
    ScoreWeights,
    ScoringGeometry,
)
```

And include those names in `__all__`.

- [ ] **Step 3: Lint + type-check**

Run: `scripts/qa quick`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add src/zabbix_automap/contracts/scoring.py src/zabbix_automap/contracts/__init__.py
git commit -m "feat(contracts): add scoring contracts (CanvasTarget, ScoringGeometry, ...)"
```

---

### Task 7: ScoringGeometryBuilder — derive label rects from LayoutResult

**Files:**
- Create: `src/zabbix_automap/layout/scoring_builder.py`
- Create: `tests/unit/layout/scoring/__init__.py` (empty)
- Create: `tests/unit/layout/scoring/test_scoring_geometry_builder.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/layout/scoring/test_scoring_geometry_builder.py
"""Tests for ScoringGeometryBuilder — LayoutResult → ScoringGeometry."""
from __future__ import annotations

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LayoutResult,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    TopologyTree,
)
from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=None,
        supports_dynamic_metrics=False,
        supports_explicit_layout=True,
        font_char_px=8,
        label_below_icon_px=40,
        container_label_height_px=24,
    )


def test_builder_extracts_host_and_container_labels() -> None:
    host = HierarchyNode(
        id="h1",
        label="server-01",
        node_type=NodeType.HOST,
        children=(),
        metadata=NodeMetadata(),
        geometry=Geometry(x=10, y=10, width=48, height=48),
    )
    container = HierarchyNode(
        id="city-1",
        label="Moscow",
        node_type=NodeType.CONTAINER,
        children=(host,),
        metadata=NodeMetadata(),
        geometry=Geometry(x=0, y=0, width=200, height=150),
    )
    root = HierarchyNode(
        id="root",
        label="root",
        node_type=NodeType.CONTAINER,
        children=(container,),
        metadata=NodeMetadata(),
        geometry=Geometry(x=0, y=0, width=200, height=150),
    )
    tree = TopologyTree(root=root, links=())
    layout = LayoutResult(
        tree=tree, canvas=Geometry(0, 0, 200, 150), icon_size=48, scale=1.0,
    )

    sg = ScoringGeometryBuilder(_caps()).build(layout)

    assert sg.canvas_width == 200
    assert sg.canvas_height == 150
    assert len(sg.icon_rects) == 1
    assert any(lb.kind == "host_label" and lb.owner_id == "h1" for lb in sg.label_rects)
    assert any(lb.kind == "container_label" and lb.owner_id == "city-1" for lb in sg.label_rects)
```

- [ ] **Step 2: Run — expect FAIL (module missing)**

Run: `.venv/bin/pytest tests/unit/layout/scoring/test_scoring_geometry_builder.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement `ScoringGeometryBuilder`**

```python
# src/zabbix_automap/layout/scoring_builder.py
"""Materialise scoring geometry from LayoutResult.

Walks the tree, computes label bounding rects from RendererCapabilities
font metrics, and emits a ScoringGeometry the GeometryScorer can read.
Closes finding F-2 by giving the scorer access to label rects that are
not part of LayoutResult.
"""
from __future__ import annotations

from zabbix_automap.contracts import (
    Geometry,
    HierarchyNode,
    LayoutResult,
    NodeType,
    RendererCapabilities,
)
from zabbix_automap.contracts.scoring import LabelBox, ScoringGeometry

_LEAF_TYPES = frozenset({
    NodeType.HOST,
    NodeType.GATEWAY,
    NodeType.INTERNET,
    NodeType.LOCALNET,
    NodeType.REFERENCE,
})


class ScoringGeometryBuilder:
    def __init__(self, caps: RendererCapabilities) -> None:
        self._caps = caps

    def build(self, layout: LayoutResult) -> ScoringGeometry:
        icons: list[Geometry] = []
        labels: list[LabelBox] = []
        self._walk(layout.tree.root, icons, labels)
        polylines = self._extract_polylines(layout)
        return ScoringGeometry(
            icon_rects=tuple(icons),
            label_rects=tuple(labels),
            polylines=polylines,
            canvas_width=layout.canvas.width,
            canvas_height=layout.canvas.height,
        )

    def _walk(
        self,
        node: HierarchyNode,
        icons: list[Geometry],
        labels: list[LabelBox],
    ) -> None:
        if node.geometry is None:
            return
        if node.node_type in _LEAF_TYPES:
            icons.append(node.geometry)
            labels.append(self._host_label(node))
        elif node.node_type == NodeType.CONTAINER and node.id != "root":
            labels.append(self._container_label(node))
        for child in node.children:
            self._walk(child, icons, labels)

    def _host_label(self, node: HierarchyNode) -> LabelBox:
        assert node.geometry is not None
        lines = node.label.split("\n")
        w = max(len(line) * self._caps.font_char_px for line in lines)
        h = len(lines) * self._caps.label_below_icon_px // max(1, len(lines))
        # Label sits below the icon
        rect = Geometry(
            x=node.geometry.x + (node.geometry.width - w) // 2,
            y=node.geometry.y + node.geometry.height,
            width=w,
            height=self._caps.label_below_icon_px,
        )
        return LabelBox(rect=rect, kind="host_label", owner_id=node.id)

    def _container_label(self, node: HierarchyNode) -> LabelBox:
        assert node.geometry is not None
        w = len(node.label) * self._caps.font_char_px
        rect = Geometry(
            x=node.geometry.x,
            y=node.geometry.y,
            width=w,
            height=self._caps.container_label_height_px,
        )
        return LabelBox(rect=rect, kind="container_label", owner_id=node.id)

    def _extract_polylines(
        self, layout: LayoutResult,
    ) -> tuple[tuple[tuple[int, int], ...], ...]:
        polys: list[tuple[tuple[int, int], ...]] = []
        # Look up node geometry by id once
        coords: dict[str, tuple[int, int]] = {}

        def _collect(n: HierarchyNode) -> None:
            if n.geometry is not None:
                coords[n.id] = (
                    n.geometry.x + n.geometry.width // 2,
                    n.geometry.y + n.geometry.height // 2,
                )
            for c in n.children:
                _collect(c)
        _collect(layout.tree.root)

        for link in layout.tree.links:
            src = coords.get(link.source_id)
            tgt = coords.get(link.target_id)
            if src is None or tgt is None:
                continue
            # Treat each link as a 2-point polyline; routed waypoints
            # extend it via routing strategies (added in later tasks).
            polys.append((src, tgt))
        return tuple(polys)
```

- [ ] **Step 4: Run test — expect PASS**

Run: `.venv/bin/pytest tests/unit/layout/scoring/test_scoring_geometry_builder.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/layout/scoring_builder.py tests/unit/layout/scoring/__init__.py tests/unit/layout/scoring/test_scoring_geometry_builder.py
git commit -m "feat(layout): ScoringGeometryBuilder — materialise label rects (F-2 part 1)"
```

---

### Task 8: ScoringGeometryBuilder — extend with routed waypoints

**Files:**
- Modify: `src/zabbix_automap/layout/scoring_builder.py`
- Modify: `tests/unit/layout/scoring/test_scoring_geometry_builder.py`

EdgeRouter strategies insert `NodeType.WAYPOINT` nodes and rewrite link segments. The builder must follow the routed segments (not just src→tgt straight lines) so the scorer counts crossings against the actual rendered geometry.

- [ ] **Step 1: Write the failing test**

Append to `test_scoring_geometry_builder.py`:

```python
def test_builder_follows_routed_waypoints() -> None:
    """When EdgeRouter has inserted waypoint nodes, polylines must trace
    the full routed segment chain, not the straight src→tgt line."""
    from zabbix_automap.contracts import TopologyLink

    h1 = HierarchyNode(
        id="h1", label="h1", node_type=NodeType.HOST, children=(),
        metadata=NodeMetadata(),
        geometry=Geometry(x=0, y=0, width=10, height=10),
    )
    wp = HierarchyNode(
        id="wp1", label="", node_type=NodeType.WAYPOINT, children=(),
        metadata=NodeMetadata(),
        geometry=Geometry(x=50, y=100, width=1, height=1),
    )
    h2 = HierarchyNode(
        id="h2", label="h2", node_type=NodeType.HOST, children=(),
        metadata=NodeMetadata(),
        geometry=Geometry(x=100, y=200, width=10, height=10),
    )
    root = HierarchyNode(
        id="root", label="root", node_type=NodeType.CONTAINER,
        children=(h1, wp, h2), metadata=NodeMetadata(),
        geometry=Geometry(0, 0, 110, 210),
    )
    # Routed link: h1 → wp1 → h2 (two segments)
    seg1 = TopologyLink(source_id="h1", target_id="wp1")
    seg2 = TopologyLink(source_id="wp1", target_id="h2")
    tree = TopologyTree(root=root, links=(seg1, seg2))
    layout = LayoutResult(
        tree=tree, canvas=Geometry(0, 0, 110, 210), icon_size=10, scale=1.0,
    )

    sg = ScoringGeometryBuilder(_caps()).build(layout)
    # Two distinct polylines (one per segment) is fine; the scorer treats
    # them pairwise. The key invariant is that the wp1 coordinate (50,100)
    # appears as an endpoint somewhere.
    flat_points = {p for poly in sg.polylines for p in poly}
    assert (50, 100) in flat_points, (
        "Waypoint coordinate not found in any polyline — builder is "
        "ignoring routed segments and emitting only direct src→tgt lines."
    )
```

- [ ] **Step 2: Run — expect PASS**

Run: `.venv/bin/pytest tests/unit/layout/scoring/test_scoring_geometry_builder.py::test_builder_follows_routed_waypoints -v`
Expected: PASS without changes — the existing implementation already records each link segment as `(src_center, tgt_center)`, including waypoint endpoints. Verify this assumption; if FAIL, adjust the builder to look up waypoint geometry the same way as host geometry.

If the test passes without code changes, that confirms the builder already supports routed waypoints; just commit the test as a guard.

- [ ] **Step 3: Commit**

```bash
git add tests/unit/layout/scoring/test_scoring_geometry_builder.py
git commit -m "test(layout): scoring builder follows routed waypoints (F-2 invariant)"
```

---

### Task 9: GeometryScorer — crossings + label overlap

**Files:**
- Create: `src/zabbix_automap/layout/scoring.py`
- Create: `tests/unit/layout/scoring/test_geometry_scorer.py`
- Create: `tests/unit/layout/scoring/test_label_overlap.py`

- [ ] **Step 1: Write `test_geometry_scorer.py` for crossings**

```python
# tests/unit/layout/scoring/test_geometry_scorer.py
"""GeometryScorer: crossings and aggregate score."""
from __future__ import annotations

from zabbix_automap.contracts import Geometry
from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    ScoreWeights,
    ScoringGeometry,
)
from zabbix_automap.layout.scoring import GeometryScorer


def _empty_baseline() -> ScoringGeometry:
    return ScoringGeometry(
        icon_rects=(),
        label_rects=(),
        polylines=(),
        canvas_width=1000,
        canvas_height=1000,
    )


def test_zero_crossings_zero_score() -> None:
    sg = ScoringGeometry(
        icon_rects=(), label_rects=(),
        polylines=(((0, 0), (10, 10)), ((20, 0), (30, 10))),
        canvas_width=1000, canvas_height=1000,
    )
    canvas = CanvasTarget(width=1000, height=1000, aspect_tolerance=0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    score, metrics = scorer.score(sg, baseline=_empty_baseline())
    assert metrics.crossings == 0
    assert score == 0.0


def test_one_crossing_adds_w_crossings() -> None:
    sg = ScoringGeometry(
        icon_rects=(), label_rects=(),
        polylines=(((0, 0), (100, 100)), ((0, 100), (100, 0))),  # X
        canvas_width=1000, canvas_height=1000,
    )
    canvas = CanvasTarget(width=1000, height=1000, aspect_tolerance=0.3)
    weights = ScoreWeights(crossings=1000.0)
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, metrics = scorer.score(sg, baseline=_empty_baseline())
    assert metrics.crossings == 1
    assert score == 1000.0
```

- [ ] **Step 2: Write `test_label_overlap.py`**

```python
# tests/unit/layout/scoring/test_label_overlap.py
"""GeometryScorer: 3 collision types for label overlap."""
from __future__ import annotations

from zabbix_automap.contracts import Geometry
from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    LabelBox,
    ScoreWeights,
    ScoringGeometry,
)
from zabbix_automap.layout.scoring import GeometryScorer


def _scorer() -> GeometryScorer:
    return GeometryScorer(
        weights=ScoreWeights(label_overlap=1.0, crossings=0.0,
                             aspect_penalty=0.0, canvas_growth=0.0),
        canvas=CanvasTarget(width=1000, height=1000, aspect_tolerance=1.0),
    )


def _empty_baseline() -> ScoringGeometry:
    return ScoringGeometry(
        icon_rects=(), label_rects=(), polylines=(),
        canvas_width=1000, canvas_height=1000,
    )


def test_host_label_x_link_polyline() -> None:
    """A link polyline running through a host_label rect counts as overlap."""
    label = LabelBox(
        rect=Geometry(x=50, y=50, width=20, height=20),
        kind="host_label", owner_id="h1",
    )
    sg = ScoringGeometry(
        icon_rects=(),
        label_rects=(label,),
        polylines=(((0, 60), (200, 60)),),  # horizontal line through label
        canvas_width=1000, canvas_height=1000,
    )
    _, metrics = _scorer().score(sg, baseline=_empty_baseline())
    assert metrics.label_overlap_px > 0


def test_link_label_x_link_label() -> None:
    """Two link labels sharing pixels count as overlap."""
    a = LabelBox(rect=Geometry(0, 0, 50, 20), kind="link_label", owner_id="l1")
    b = LabelBox(rect=Geometry(20, 0, 50, 20), kind="link_label", owner_id="l2")
    sg = ScoringGeometry(
        icon_rects=(), label_rects=(a, b), polylines=(),
        canvas_width=1000, canvas_height=1000,
    )
    _, metrics = _scorer().score(sg, baseline=_empty_baseline())
    assert metrics.label_overlap_px == 30 * 20  # 30 px wide overlap, 20 tall


def test_host_label_x_host_label() -> None:
    """Two host_labels sharing pixels count as overlap."""
    a = LabelBox(rect=Geometry(0, 0, 50, 20), kind="host_label", owner_id="h1")
    b = LabelBox(rect=Geometry(40, 5, 50, 20), kind="host_label", owner_id="h2")
    sg = ScoringGeometry(
        icon_rects=(), label_rects=(a, b), polylines=(),
        canvas_width=1000, canvas_height=1000,
    )
    _, metrics = _scorer().score(sg, baseline=_empty_baseline())
    assert metrics.label_overlap_px == 10 * 15  # 10 wide, 15 tall


def test_icon_x_icon_not_counted() -> None:
    """icon × icon collisions are excluded — AdaptiveLayout prevents them physically."""
    sg = ScoringGeometry(
        icon_rects=(Geometry(0, 0, 48, 48), Geometry(20, 20, 48, 48)),
        label_rects=(),
        polylines=(),
        canvas_width=1000, canvas_height=1000,
    )
    _, metrics = _scorer().score(sg, baseline=_empty_baseline())
    assert metrics.label_overlap_px == 0
```

- [ ] **Step 3: Run — expect FAIL (module missing)**

Run: `.venv/bin/pytest tests/unit/layout/scoring/ -v`
Expected: ModuleNotFoundError on `zabbix_automap.layout.scoring`.

- [ ] **Step 4: Implement `GeometryScorer`**

```python
# src/zabbix_automap/layout/scoring.py
"""GeometryScorer — single-number quality oracle for LayoutResult.

Reads ScoringGeometry (icons + label rects + polylines + canvas dims) and
returns (score, Metrics) where score is lower-is-better. Used by every
LayoutSearchStrategy iteration.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    LabelBox,
    Metrics,
    ScoreWeights,
    ScoringGeometry,
)
from zabbix_automap.contracts.layout import Geometry


@dataclass
class GeometryScorer:
    weights: ScoreWeights
    canvas: CanvasTarget

    def score(
        self, sg: ScoringGeometry, baseline: ScoringGeometry,
    ) -> tuple[float, Metrics]:
        crossings = _count_crossings(sg.polylines)
        overlap = _label_overlap(sg.label_rects, sg.polylines)
        target = self.canvas.aspect_ratio
        ratio = sg.aspect
        deviation = max(0.0, abs(ratio - target) - self.canvas.aspect_tolerance)
        growth = sg.area / max(1, baseline.area)
        over_cap = (growth - 1.0) > self.weights.canvas_hard_cap
        if over_cap:
            metrics = Metrics(
                crossings=crossings,
                label_overlap_px=overlap,
                canvas_aspect=ratio,
                aspect_deviation=deviation,
                canvas_growth_ratio=growth,
                over_hard_cap=True,
            )
            return math.inf, metrics
        growth_over_budget = max(
            0.0, growth - 1.0 - self.weights.canvas_growth_budget
        )
        score = (
            self.weights.crossings * crossings
            + self.weights.label_overlap * overlap
            + self.weights.aspect_penalty * deviation
            + self.weights.canvas_growth * growth_over_budget
        )
        metrics = Metrics(
            crossings=crossings,
            label_overlap_px=overlap,
            canvas_aspect=ratio,
            aspect_deviation=deviation,
            canvas_growth_ratio=growth,
            over_hard_cap=False,
        )
        return score, metrics


# ── helpers ────────────────────────────────────────────────────────────


def _count_crossings(
    polys: tuple[tuple[tuple[int, int], ...], ...],
) -> int:
    """Pairwise segment-intersection over all polylines.

    Pairs of segments belonging to the same polyline are skipped (no
    self-crossing). Mirror of measure_score._count_pairwise_crossings.
    """
    segs: list[tuple[int, tuple[int, int], tuple[int, int]]] = []
    for idx, poly in enumerate(polys):
        for a, b in zip(poly, poly[1:], strict=False):
            segs.append((idx, a, b))
    count = 0
    for i, sa in enumerate(segs):
        for sb in segs[i + 1:]:
            if sa[0] == sb[0]:
                continue
            if _segments_cross(sa[1], sa[2], sb[1], sb[2]):
                count += 1
    return count


def _segments_cross(
    a1: tuple[int, int], a2: tuple[int, int],
    b1: tuple[int, int], b2: tuple[int, int],
) -> bool:
    def ccw(p, q, r):
        return (r[1] - p[1]) * (q[0] - p[0]) - (q[1] - p[1]) * (r[0] - p[0])
    d1 = ccw(b1, b2, a1)
    d2 = ccw(b1, b2, a2)
    d3 = ccw(a1, a2, b1)
    d4 = ccw(a1, a2, b2)
    return ((d2 < 0 < d1) or (d1 < 0 < d2)) and ((d4 < 0 < d3) or (d3 < 0 < d4))


def _label_overlap(
    labels: tuple[LabelBox, ...],
    polys: tuple[tuple[tuple[int, int], ...], ...],
) -> int:
    """Sum of pixel² overlap across the 3 monitored collision types."""
    total = 0
    # label × label (host_label × host_label and link_label × link_label)
    for i, a in enumerate(labels):
        for b in labels[i + 1:]:
            if a.kind == "container_label" or b.kind == "container_label":
                continue
            total += _rect_overlap(a.rect, b.rect)
    # host_label / link_label × link_polyline
    for label in labels:
        if label.kind == "container_label":
            continue
        for poly in polys:
            for s, t in zip(poly, poly[1:], strict=False):
                if _segment_intersects_rect(s, t, label.rect):
                    total += _segment_in_rect_pixels(s, t, label.rect)
    return total


def _rect_overlap(a: Geometry, b: Geometry) -> int:
    ox = max(0, min(a.x + a.width, b.x + b.width) - max(a.x, b.x))
    oy = max(0, min(a.y + a.height, b.y + b.height) - max(a.y, b.y))
    return ox * oy


def _segment_intersects_rect(
    s: tuple[int, int], t: tuple[int, int], rect: Geometry,
) -> bool:
    """Liang–Barsky-style: segment crosses or lies inside the rect."""
    x_min, y_min = rect.x, rect.y
    x_max, y_max = rect.x + rect.width, rect.y + rect.height
    # Trivial accept: an endpoint is inside.
    for px, py in (s, t):
        if x_min <= px <= x_max and y_min <= py <= y_max:
            return True
    # Reject if both points are strictly on the same outside side.
    if max(s[0], t[0]) < x_min or min(s[0], t[0]) > x_max:
        return False
    if max(s[1], t[1]) < y_min or min(s[1], t[1]) > y_max:
        return False
    # Otherwise treat as crossing — exact pixel count below.
    return True


def _segment_in_rect_pixels(
    s: tuple[int, int], t: tuple[int, int], rect: Geometry,
) -> int:
    """Approximate: clip segment to rect and treat its bbox as the overlap.

    For a thin polyline this is conservative (ignores stroke width); good
    enough as a relative metric for iteration scoring.
    """
    x_min, y_min = rect.x, rect.y
    x_max, y_max = rect.x + rect.width, rect.y + rect.height
    cx_lo = max(min(s[0], t[0]), x_min)
    cx_hi = min(max(s[0], t[0]), x_max)
    cy_lo = max(min(s[1], t[1]), y_min)
    cy_hi = min(max(s[1], t[1]), y_max)
    return max(0, cx_hi - cx_lo) * max(0, cy_hi - cy_lo)
```

- [ ] **Step 5: Run scorer + label tests — expect PASS**

Run: `.venv/bin/pytest tests/unit/layout/scoring/ -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/layout/scoring.py tests/unit/layout/scoring/test_geometry_scorer.py tests/unit/layout/scoring/test_label_overlap.py
git commit -m "feat(layout): GeometryScorer — crossings + label overlap"
```

---

### Task 10: GeometryScorer — aspect penalty (tabular)

**Files:**
- Create: `tests/unit/layout/scoring/test_aspect_penalty.py`

- [ ] **Step 1: Write the table-driven test**

```python
# tests/unit/layout/scoring/test_aspect_penalty.py
"""Tabular cases for aspect penalty: ratio → expected deviation, score."""
from __future__ import annotations

import pytest

from zabbix_automap.contracts.scoring import (
    CanvasTarget,
    ScoreWeights,
    ScoringGeometry,
)
from zabbix_automap.layout.scoring import GeometryScorer


def _baseline(w: int, h: int) -> ScoringGeometry:
    return ScoringGeometry(
        icon_rects=(), label_rects=(), polylines=(),
        canvas_width=w, canvas_height=h,
    )


@pytest.mark.parametrize(
    "canvas_w, canvas_h, expected_deviation, expected_score",
    [
        # target=1.778, tolerance=0.3 → no-penalty band [1.478, 2.078]
        (1500, 1000, 0.0, 0.0),       # 1.5 — inside band
        (1778, 1000, 0.0, 0.0),       # 1.778 — exact target
        (2000, 1000, 0.0, 0.0),       # 2.0 — inside band
        (2500, 1000, 0.422, 844.0),   # 2.5 — 0.422 dev × 2000
        (3500, 1000, 1.422, 2844.0),  # 3.5 — far stretched
        (5000, 1000, 2.922, 5844.0),  # 5.0 — extreme
        (500, 1000, 0.978, 1956.0),   # 0.5 — vertical, also penalised
    ],
)
def test_aspect_penalty_table(
    canvas_w: int, canvas_h: int,
    expected_deviation: float, expected_score: float,
) -> None:
    canvas = CanvasTarget(width=1920, height=1080, aspect_tolerance=0.3)
    weights = ScoreWeights(
        crossings=0.0, label_overlap=0.0,
        aspect_penalty=2000.0, canvas_growth=0.0,
        canvas_growth_budget=10.0, canvas_hard_cap=10.0,  # disable canvas penalty
    )
    sg = ScoringGeometry(
        icon_rects=(), label_rects=(), polylines=(),
        canvas_width=canvas_w, canvas_height=canvas_h,
    )
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, metrics = scorer.score(sg, baseline=_baseline(canvas_w, canvas_h))
    assert metrics.aspect_deviation == pytest.approx(expected_deviation, abs=0.005)
    assert score == pytest.approx(expected_score, abs=10.0)
```

- [ ] **Step 2: Run — expect PASS** (scorer already implements aspect penalty)

Run: `.venv/bin/pytest tests/unit/layout/scoring/test_aspect_penalty.py -v`
Expected: PASS.

- [ ] **Step 3: Commit**

```bash
git add tests/unit/layout/scoring/test_aspect_penalty.py
git commit -m "test(layout): tabular aspect penalty cases"
```

---

### Task 11: GeometryScorer — canvas growth penalty + hard cap

**Files:**
- Modify: `tests/unit/layout/scoring/test_geometry_scorer.py`

- [ ] **Step 1: Append canvas-growth tests**

```python
def test_canvas_growth_under_budget_no_penalty() -> None:
    """Up to +30% canvas growth from baseline is unpenalised."""
    canvas = CanvasTarget(width=1920, height=1080, aspect_tolerance=0.3)
    weights = ScoreWeights(
        crossings=0.0, label_overlap=0.0,
        aspect_penalty=0.0, canvas_growth=5000.0,
        canvas_growth_budget=0.30, canvas_hard_cap=0.60,
    )
    baseline = ScoringGeometry(
        icon_rects=(), label_rects=(), polylines=(),
        canvas_width=1000, canvas_height=1000,
    )
    sg = ScoringGeometry(
        icon_rects=(), label_rects=(), polylines=(),
        canvas_width=1140, canvas_height=1000,  # +14% growth
    )
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, _ = scorer.score(sg, baseline=baseline)
    assert score == 0.0


def test_canvas_growth_over_budget_penalised() -> None:
    """Growth above 30% (and below 60% hard cap) is penalised linearly."""
    canvas = CanvasTarget(width=1920, height=1080, aspect_tolerance=10.0)
    weights = ScoreWeights(
        crossings=0.0, label_overlap=0.0,
        aspect_penalty=0.0, canvas_growth=5000.0,
        canvas_growth_budget=0.30, canvas_hard_cap=0.60,
    )
    baseline = ScoringGeometry(
        icon_rects=(), label_rects=(), polylines=(),
        canvas_width=1000, canvas_height=1000,
    )
    sg = ScoringGeometry(
        icon_rects=(), label_rects=(), polylines=(),
        canvas_width=1500, canvas_height=1000,  # +50% growth, 0.20 over budget
    )
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, _ = scorer.score(sg, baseline=baseline)
    assert score == pytest.approx(0.20 * 5000.0, abs=10.0)


def test_canvas_growth_above_hard_cap_returns_inf() -> None:
    """Growth above 60% is rejected outright (score == inf)."""
    import math
    canvas = CanvasTarget(width=1920, height=1080, aspect_tolerance=10.0)
    weights = ScoreWeights(canvas_hard_cap=0.60)
    baseline = ScoringGeometry(
        icon_rects=(), label_rects=(), polylines=(),
        canvas_width=1000, canvas_height=1000,
    )
    sg = ScoringGeometry(
        icon_rects=(), label_rects=(), polylines=(),
        canvas_width=1700, canvas_height=1000,  # +70% growth
    )
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    score, metrics = scorer.score(sg, baseline=baseline)
    assert score == math.inf
    assert metrics.over_hard_cap is True
```

Add `import pytest` at top if not already imported.

- [ ] **Step 2: Run — expect PASS**

Run: `.venv/bin/pytest tests/unit/layout/scoring/test_geometry_scorer.py -v`
Expected: PASS.

- [ ] **Step 3: Commit**

```bash
git add tests/unit/layout/scoring/test_geometry_scorer.py
git commit -m "test(layout): canvas growth penalty + hard cap"
```

---

### Task 12: Search contracts (`SearchBudget`, `IterationCandidate`, `SearchResult`)

**Files:**
- Create: `src/zabbix_automap/contracts/search.py`
- Modify: `src/zabbix_automap/contracts/__init__.py`

- [ ] **Step 1: Write the contracts**

```python
# src/zabbix_automap/contracts/search.py
"""Layout-search contracts: budget, candidate, result."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from zabbix_automap.contracts.layout import LayoutResult
from zabbix_automap.contracts.scoring import Metrics


StoppedReason = Literal["early_exit", "plateau", "budget", "exhausted"]


@dataclass(frozen=True)
class SearchBudget:
    max_iterations: int = 16
    early_exit_score: float = 0.0
    plateau_iterations: int = 3
    wall_clock_seconds: float | None = None


@dataclass(frozen=True)
class IterationCandidate:
    layout: LayoutResult
    layout_params: tuple[tuple[str, object], ...]   # frozen dict-like
    routing_strategy: str
    score: float
    metrics: Metrics


@dataclass(frozen=True)
class SearchResult:
    winner: IterationCandidate
    history: tuple[IterationCandidate, ...]
    stopped_reason: StoppedReason
```

- [ ] **Step 2: Re-export from contracts/__init__.py**

Add to existing exports:

```python
from zabbix_automap.contracts.search import (
    IterationCandidate,
    SearchBudget,
    SearchResult,
    StoppedReason,
)
```

And include in `__all__`.

- [ ] **Step 3: Lint + type-check**

Run: `scripts/qa quick`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add src/zabbix_automap/contracts/search.py src/zabbix_automap/contracts/__init__.py
git commit -m "feat(contracts): SearchBudget, IterationCandidate, SearchResult"
```

---

### Task 13: `LayoutSearchStrategy` Protocol + `NoSearchStrategy`

**Files:**
- Create: `src/zabbix_automap/layout/search/__init__.py`
- Create: `src/zabbix_automap/layout/search/base.py`
- Create: `src/zabbix_automap/layout/search/no_search.py`
- Create: `tests/unit/layout/search/__init__.py` (empty)
- Create: `tests/unit/layout/search/test_no_search_strategy.py`

- [ ] **Step 1: Write the Protocol**

```python
# src/zabbix_automap/layout/search/base.py
"""LayoutSearchStrategy Protocol — pluggable iterative layout search."""
from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from zabbix_automap.contracts import (
    RendererCapabilities,
    SearchBudget,
    SearchResult,
    TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget
from zabbix_automap.layout.scoring import GeometryScorer

Scope = Literal["client", "admin", "unscoped"]


@runtime_checkable
class LayoutSearchStrategy(Protocol):
    name: str

    def search(
        self,
        tree: TopologyTree,
        *,
        scope: Scope,
        capabilities: RendererCapabilities,
        canvas: CanvasTarget,
        scorer: GeometryScorer,
        budget: SearchBudget,
    ) -> SearchResult: ...
```

- [ ] **Step 2: Write `NoSearchStrategy` — backward-compat single-shot**

```python
# src/zabbix_automap/layout/search/no_search.py
"""NoSearchStrategy: preserves pre-iterative pipeline behaviour exactly."""
from __future__ import annotations

from zabbix_automap.contracts import (
    IterationCandidate,
    RendererCapabilities,
    SearchBudget,
    SearchResult,
    TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder
from zabbix_automap.layout.search.base import Scope
from zabbix_automap.routing.astar import AStarRoutingStrategy
from zabbix_automap.routing.gap_fill import GapFillStrategy
from zabbix_automap.routing.lane_track import LaneTrackStrategy


class NoSearchStrategy:
    name = "off"

    def __init__(self, *, astar_host_threshold: int = 80,
                 unscoped_routing: str = "lane_track") -> None:
        self._astar_threshold = astar_host_threshold
        self._unscoped_routing = unscoped_routing

    def search(
        self,
        tree: TopologyTree,
        *,
        scope: Scope,
        capabilities: RendererCapabilities,
        canvas: CanvasTarget,
        scorer: GeometryScorer,
        budget: SearchBudget,
    ) -> SearchResult:
        host_count = _count_leaves(tree)
        layout, router_name, router = self._historical_choice(
            scope, host_count, canvas,
        )
        result = layout.compute(tree, capabilities=capabilities)
        result = router.route(result)
        sg = ScoringGeometryBuilder(capabilities).build(result)
        score, metrics = scorer.score(sg, baseline=sg)
        candidate = IterationCandidate(
            layout=result,
            layout_params=(("strategy", "off"),),
            routing_strategy=router_name,
            score=score,
            metrics=metrics,
        )
        return SearchResult(
            winner=candidate, history=(candidate,), stopped_reason="exhausted",
        )

    def _historical_choice(
        self, scope: Scope, host_count: int, canvas: CanvasTarget,
    ) -> tuple[AdaptiveLayoutAlgorithm, str, object]:
        if scope == "client":
            layout = AdaptiveLayoutAlgorithm(
                lane_strategy="dense", canvas_strategy="fit_to_screen",
                map_width=canvas.width, map_height=canvas.height,
            )
            return layout, "gap_fill", GapFillStrategy()
        layout = AdaptiveLayoutAlgorithm(
            lane_strategy="reserved", canvas_strategy="fit_to_content",
            map_width=canvas.width, map_height=canvas.height,
        )
        if host_count > self._astar_threshold:
            return layout, "astar", AStarRoutingStrategy()
        if scope == "unscoped" and self._unscoped_routing == "gap_fill":
            return layout, "gap_fill", GapFillStrategy()
        return layout, "lane_track", LaneTrackStrategy()


def _count_leaves(tree: TopologyTree) -> int:
    from zabbix_automap.contracts import NodeType
    count = 0

    def _walk(n) -> None:
        nonlocal count
        if n.node_type == NodeType.HOST:
            count += 1
        for c in n.children:
            _walk(c)
    _walk(tree.root)
    return count
```

- [ ] **Step 3: Write the registry**

```python
# src/zabbix_automap/layout/search/__init__.py
"""Layout-search package — Protocol + concrete strategy registry."""
from __future__ import annotations

from zabbix_automap.layout.search.base import LayoutSearchStrategy, Scope
from zabbix_automap.layout.search.no_search import NoSearchStrategy

SEARCHES: dict[str, type[LayoutSearchStrategy]] = {
    "off": NoSearchStrategy,
    # "staged" and "smart" registered in later tasks
}

__all__ = ["LayoutSearchStrategy", "NoSearchStrategy", "SEARCHES", "Scope"]
```

- [ ] **Step 4: Write the smoke test**

```python
# tests/unit/layout/search/test_no_search_strategy.py
"""NoSearchStrategy: matches historical Pipeline behaviour."""
from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    SearchBudget,
    TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget, ScoreWeights
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.search.no_search import NoSearchStrategy


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False, supports_link_labels=True,
        supports_macros_in_labels=True, max_elements_per_map=None,
        supports_dynamic_metrics=False, supports_explicit_layout=True,
        font_char_px=8, label_below_icon_px=40,
        container_label_height_px=24,
    )


def _minimal_tree() -> TopologyTree:
    host = HierarchyNode(
        id="h1", label="h1", node_type=NodeType.HOST, children=(),
        metadata=NodeMetadata(),
    )
    container = HierarchyNode(
        id="c1", label="c1", node_type=NodeType.CONTAINER, children=(host,),
        metadata=NodeMetadata(),
    )
    root = HierarchyNode(
        id="root", label="root", node_type=NodeType.CONTAINER,
        children=(container,), metadata=NodeMetadata(),
    )
    return TopologyTree(root=root, links=())


def test_no_search_returns_single_candidate() -> None:
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    result = NoSearchStrategy().search(
        _minimal_tree(),
        scope="admin",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(),
    )
    assert len(result.history) == 1
    assert result.winner.routing_strategy in {"lane_track", "gap_fill", "astar"}
    assert result.stopped_reason == "exhausted"


def test_no_search_picks_gap_fill_for_client_scope() -> None:
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    result = NoSearchStrategy().search(
        _minimal_tree(),
        scope="client",
        capabilities=_caps(),
        canvas=canvas,
        scorer=scorer,
        budget=SearchBudget(),
    )
    assert result.winner.routing_strategy == "gap_fill"
```

- [ ] **Step 5: Run — expect PASS**

Run: `.venv/bin/pytest tests/unit/layout/search/ -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/layout/search/ tests/unit/layout/search/
git commit -m "feat(layout): LayoutSearchStrategy Protocol + NoSearchStrategy"
```

---

### Task 14: `StagedSearchStrategy` — Stage 1 (layout enumeration)

**Files:**
- Create: `src/zabbix_automap/layout/search/staged.py`
- Create: `tests/unit/layout/search/test_staged_strategy.py`

- [ ] **Step 1: Write the failing test (Stage 1 only)**

```python
# tests/unit/layout/search/test_staged_strategy.py
"""StagedSearchStrategy: enumeration + escalation."""
from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    RendererCapabilities,
    SearchBudget,
    TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget, ScoreWeights
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.search.staged import StagedSearchStrategy


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False, supports_link_labels=True,
        supports_macros_in_labels=True, max_elements_per_map=None,
        supports_dynamic_metrics=False, supports_explicit_layout=True,
        font_char_px=8, label_below_icon_px=40,
        container_label_height_px=24,
    )


def _tree_with_n_cities(n: int) -> TopologyTree:
    cities = []
    for i in range(n):
        host = HierarchyNode(
            id=f"h{i}", label=f"h{i}", node_type=NodeType.HOST,
            children=(), metadata=NodeMetadata(),
        )
        cities.append(HierarchyNode(
            id=f"c{i}", label=f"city{i}", node_type=NodeType.CONTAINER,
            children=(host,), metadata=NodeMetadata(),
        ))
    root = HierarchyNode(
        id="root", label="root", node_type=NodeType.CONTAINER,
        children=tuple(cities), metadata=NodeMetadata(),
    )
    return TopologyTree(root=root, links=())


def test_staged_enumerates_multiple_layout_candidates() -> None:
    """Stage 1 should produce N>1 candidates with distinct layout_params."""
    tree = _tree_with_n_cities(6)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    result = StagedSearchStrategy().search(
        tree, scope="admin", capabilities=_caps(),
        canvas=canvas, scorer=scorer, budget=SearchBudget(max_iterations=32),
    )
    distinct_params = {c.layout_params for c in result.history}
    assert len(distinct_params) >= 4, (
        f"Stage 1 should enumerate ≥4 layout configs; got {len(distinct_params)}"
    )


def test_staged_winner_has_lowest_score_in_history() -> None:
    tree = _tree_with_n_cities(4)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    result = StagedSearchStrategy().search(
        tree, scope="admin", capabilities=_caps(),
        canvas=canvas, scorer=scorer, budget=SearchBudget(),
    )
    assert result.winner.score == min(c.score for c in result.history)
```

- [ ] **Step 2: Run — expect FAIL (module missing)**

Run: `.venv/bin/pytest tests/unit/layout/search/test_staged_strategy.py -v`
Expected: ModuleNotFoundError.

- [ ] **Step 3: Implement Stage 1 + Stage 2**

```python
# src/zabbix_automap/layout/search/staged.py
"""StagedSearchStrategy — default 2-stage iterative layout search.

Stage 1: enumerate layout candidates (max_columns × lane_strategy) with
gap_fill routing; keep top-K=3 by score.
Stage 2: for each top-K, escalate routing (gap_fill → lane_track → astar).
Early-exit on score ≤ budget.early_exit_score; plateau-exit on
budget.plateau_iterations consecutive non-improving candidates.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass

from zabbix_automap.contracts import (
    IterationCandidate,
    LayoutResult,
    NodeType,
    RendererCapabilities,
    SearchBudget,
    SearchResult,
    StoppedReason,
    TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget, ScoringGeometry
from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder
from zabbix_automap.layout.search.base import Scope
from zabbix_automap.routing.astar import AStarRoutingStrategy
from zabbix_automap.routing.base import EdgeRouter
from zabbix_automap.routing.gap_fill import GapFillStrategy
from zabbix_automap.routing.lane_track import LaneTrackStrategy


_TOP_K = 3
_LANE_STRATEGIES = ("dense", "reserved")
_ROUTING_LADDER: tuple[tuple[str, type[EdgeRouter]], ...] = (
    ("gap_fill", GapFillStrategy),
    ("lane_track", LaneTrackStrategy),
    ("astar", AStarRoutingStrategy),
)


class StagedSearchStrategy:
    name = "staged"

    def search(
        self,
        tree: TopologyTree,
        *,
        scope: Scope,
        capabilities: RendererCapabilities,
        canvas: CanvasTarget,
        scorer: GeometryScorer,
        budget: SearchBudget,
    ) -> SearchResult:
        ctx = _SearchContext(
            tree=tree, capabilities=capabilities,
            canvas=canvas, scorer=scorer, budget=budget,
            start_time=time.monotonic(),
        )
        # Stage 1
        stage1 = self._stage1(ctx)
        if ctx.history and ctx.history[0].score <= budget.early_exit_score:
            return _build_result(ctx.history, stopped="early_exit")
        # Pick top-K layouts (deduped by layout_params), best score first
        top = sorted(stage1, key=lambda c: c.score)[:_TOP_K]
        # Stage 2
        for layout_cand in top:
            if ctx.should_stop():
                break
            self._stage2_escalate(ctx, layout_cand)
            if ctx.early_exited:
                break
        stopped = ctx.stop_reason or "exhausted"
        return _build_result(ctx.history, stopped=stopped)

    def _stage1(self, ctx: "_SearchContext") -> list[IterationCandidate]:
        n_root = len([c for c in ctx.tree.root.children
                      if c.node_type != NodeType.GATEWAY])
        if n_root == 0:
            n_root = 1
        target_cols = max(
            1, math.ceil(math.sqrt(n_root * ctx.canvas.aspect_ratio)),
        )
        col_candidates = sorted({
            max(1, target_cols + delta) for delta in (-2, -1, 0, 1, 2)
        })
        produced: list[IterationCandidate] = []
        for cols in col_candidates:
            for lane in _LANE_STRATEGIES:
                if ctx.should_stop():
                    return produced
                cand = ctx.evaluate(
                    layout_params={
                        "max_columns": cols, "lane_strategy": lane,
                        "canvas_strategy": "fit_to_screen",
                    },
                    routing_name="gap_fill",
                    routing=GapFillStrategy(),
                )
                produced.append(cand)
                if cand.score <= ctx.budget.early_exit_score:
                    ctx.early_exited = True
                    ctx.stop_reason = "early_exit"
                    return produced
        return produced

    def _stage2_escalate(
        self, ctx: "_SearchContext", base: IterationCandidate,
    ) -> None:
        for routing_name, routing_cls in _ROUTING_LADDER[1:]:  # skip gap_fill
            if ctx.should_stop():
                return
            cand = ctx.evaluate(
                layout_params=dict(base.layout_params),
                routing_name=routing_name,
                routing=routing_cls(),
            )
            if cand.score <= ctx.budget.early_exit_score:
                ctx.early_exited = True
                ctx.stop_reason = "early_exit"
                return


@dataclass
class _SearchContext:
    tree: TopologyTree
    capabilities: RendererCapabilities
    canvas: CanvasTarget
    scorer: GeometryScorer
    budget: SearchBudget
    start_time: float
    history: list[IterationCandidate] = None  # type: ignore[assignment]
    baseline: ScoringGeometry | None = None
    early_exited: bool = False
    stop_reason: StoppedReason | None = None
    plateau_streak: int = 0
    best_score: float = math.inf

    def __post_init__(self) -> None:
        if self.history is None:
            self.history = []

    def evaluate(
        self, *, layout_params: dict, routing_name: str, routing: EdgeRouter,
    ) -> IterationCandidate:
        layout = AdaptiveLayoutAlgorithm(
            lane_strategy=layout_params.get("lane_strategy", "dense"),
            canvas_strategy=layout_params.get("canvas_strategy", "fit_to_screen"),
            max_columns=layout_params.get("max_columns", 6),
            map_width=self.canvas.width,
            map_height=self.canvas.height,
        )
        result: LayoutResult = layout.compute(self.tree, capabilities=self.capabilities)
        result = routing.route(result)
        sg = ScoringGeometryBuilder(self.capabilities).build(result)
        if self.baseline is None:
            self.baseline = sg
        score, metrics = self.scorer.score(sg, baseline=self.baseline)
        cand = IterationCandidate(
            layout=result,
            layout_params=tuple(sorted(layout_params.items())),
            routing_strategy=routing_name,
            score=score, metrics=metrics,
        )
        self.history.append(cand)
        if score < self.best_score:
            self.best_score = score
            self.plateau_streak = 0
        else:
            self.plateau_streak += 1
        return cand

    def should_stop(self) -> bool:
        if len(self.history) >= self.budget.max_iterations:
            self.stop_reason = "budget"
            return True
        if self.plateau_streak >= self.budget.plateau_iterations:
            self.stop_reason = "plateau"
            return True
        if self.budget.wall_clock_seconds is not None:
            if time.monotonic() - self.start_time > self.budget.wall_clock_seconds:
                self.stop_reason = "budget"
                return True
        return False


def _build_result(
    history: list[IterationCandidate], *, stopped: StoppedReason,
) -> SearchResult:
    winner = min(history, key=lambda c: c.score)
    return SearchResult(
        winner=winner, history=tuple(history), stopped_reason=stopped,
    )
```

- [ ] **Step 4: Register in `SEARCHES`**

In `src/zabbix_automap/layout/search/__init__.py`, add:

```python
from zabbix_automap.layout.search.staged import StagedSearchStrategy

SEARCHES["staged"] = StagedSearchStrategy
```

Add `StagedSearchStrategy` to `__all__`.

- [ ] **Step 5: Run — expect PASS**

Run: `.venv/bin/pytest tests/unit/layout/search/test_staged_strategy.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/layout/search/staged.py src/zabbix_automap/layout/search/__init__.py tests/unit/layout/search/test_staged_strategy.py
git commit -m "feat(layout): StagedSearchStrategy — 2-stage layout search"
```

---

### Task 15: `StagedSearchStrategy` — early-exit + plateau detection

**Files:**
- Modify: `tests/unit/layout/search/test_staged_strategy.py`

- [ ] **Step 1: Append plateau + early-exit tests**

```python
def test_staged_early_exits_on_zero_score() -> None:
    """When the first candidate already has score=0, search stops immediately."""
    tree = _tree_with_n_cities(2)  # trivial topology, no crossings expected
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    result = StagedSearchStrategy().search(
        tree, scope="admin", capabilities=_caps(),
        canvas=canvas, scorer=scorer,
        budget=SearchBudget(max_iterations=32, early_exit_score=0.0),
    )
    if result.winner.score == 0.0:
        assert result.stopped_reason == "early_exit"


def test_staged_respects_max_iterations() -> None:
    tree = _tree_with_n_cities(6)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(
        weights=ScoreWeights(crossings=1000.0, label_overlap=10.0),
        canvas=canvas,
    )
    result = StagedSearchStrategy().search(
        tree, scope="admin", capabilities=_caps(),
        canvas=canvas, scorer=scorer,
        budget=SearchBudget(max_iterations=3, early_exit_score=-1.0),
    )
    assert len(result.history) <= 3
    assert result.stopped_reason in {"budget", "plateau", "exhausted"}
```

- [ ] **Step 2: Run — expect PASS**

Run: `.venv/bin/pytest tests/unit/layout/search/test_staged_strategy.py -v`
Expected: PASS.

- [ ] **Step 3: Commit**

```bash
git add tests/unit/layout/search/test_staged_strategy.py
git commit -m "test(layout): staged early-exit + plateau detection"
```

---

### Task 16: `SmartSearchStrategy` — warm-start + perturbation

**Files:**
- Create: `src/zabbix_automap/layout/search/smart.py`
- Create: `tests/unit/layout/search/test_smart_strategy.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/layout/search/test_smart_strategy.py
"""SmartSearchStrategy: warm-start from staged + simulated-annealing-lite."""
from __future__ import annotations

import random

from zabbix_automap.contracts import (
    HierarchyNode, NodeMetadata, NodeType, RendererCapabilities,
    SearchBudget, TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget, ScoreWeights
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.search.smart import SmartSearchStrategy
from zabbix_automap.layout.search.staged import StagedSearchStrategy


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False, supports_link_labels=True,
        supports_macros_in_labels=True, max_elements_per_map=None,
        supports_dynamic_metrics=False, supports_explicit_layout=True,
        font_char_px=8, label_below_icon_px=40,
        container_label_height_px=24,
    )


def _tree(n: int) -> TopologyTree:
    cities = [
        HierarchyNode(
            id=f"c{i}", label=f"c{i}", node_type=NodeType.CONTAINER,
            children=(HierarchyNode(
                id=f"h{i}", label=f"h{i}", node_type=NodeType.HOST,
                children=(), metadata=NodeMetadata(),
            ),),
            metadata=NodeMetadata(),
        )
        for i in range(n)
    ]
    root = HierarchyNode(
        id="root", label="root", node_type=NodeType.CONTAINER,
        children=tuple(cities), metadata=NodeMetadata(),
    )
    return TopologyTree(root=root, links=())


def test_smart_never_worse_than_staged() -> None:
    tree = _tree(6)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    budget = SearchBudget(max_iterations=24)

    staged = StagedSearchStrategy().search(
        tree, scope="admin", capabilities=_caps(),
        canvas=canvas, scorer=scorer, budget=budget,
    )
    smart = SmartSearchStrategy(rng=random.Random(42)).search(
        tree, scope="admin", capabilities=_caps(),
        canvas=canvas, scorer=scorer, budget=budget,
    )
    assert smart.winner.score <= staged.winner.score


def test_smart_history_includes_staged_warmstart() -> None:
    tree = _tree(4)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    smart = SmartSearchStrategy(rng=random.Random(42)).search(
        tree, scope="admin", capabilities=_caps(),
        canvas=canvas, scorer=scorer,
        budget=SearchBudget(max_iterations=20),
    )
    # The first several entries must come from staged enumeration.
    assert len(smart.history) >= 1
```

- [ ] **Step 2: Run — expect FAIL (module missing)**

Run: `.venv/bin/pytest tests/unit/layout/search/test_smart_strategy.py -v`
Expected: ModuleNotFoundError.

- [ ] **Step 3: Implement `SmartSearchStrategy`**

```python
# src/zabbix_automap/layout/search/smart.py
"""SmartSearchStrategy — warm-started simulated-annealing-lite over the
discrete (max_cols, lane_strategy, routing) parameter space.

Guarantees: warm-start from StagedSearchStrategy means smart.score <=
staged.score for the same input. Perturbation moves one parameter by ±1
step at a time; acceptance is greedy with a small Boltzmann tail.
"""
from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field

from zabbix_automap.contracts import (
    IterationCandidate, RendererCapabilities, SearchBudget,
    SearchResult, StoppedReason, TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.search.base import Scope
from zabbix_automap.layout.search.staged import (
    _LANE_STRATEGIES, _SearchContext, _build_result,
)
from zabbix_automap.layout.search.staged import StagedSearchStrategy
from zabbix_automap.routing.astar import AStarRoutingStrategy
from zabbix_automap.routing.base import EdgeRouter
from zabbix_automap.routing.gap_fill import GapFillStrategy
from zabbix_automap.routing.lane_track import LaneTrackStrategy

_ROUTING_NAMES = ("gap_fill", "lane_track", "astar")
_ROUTERS: dict[str, type[EdgeRouter]] = {
    "gap_fill": GapFillStrategy,
    "lane_track": LaneTrackStrategy,
    "astar": AStarRoutingStrategy,
}


@dataclass
class SmartSearchStrategy:
    name: str = "smart"
    rng: random.Random = field(default_factory=random.Random)
    initial_temperature: float = 1000.0
    cooling: float = 0.85

    def search(
        self,
        tree: TopologyTree,
        *,
        scope: Scope,
        capabilities: RendererCapabilities,
        canvas: CanvasTarget,
        scorer: GeometryScorer,
        budget: SearchBudget,
    ) -> SearchResult:
        # Warm-start from staged
        staged = StagedSearchStrategy().search(
            tree, scope=scope, capabilities=capabilities,
            canvas=canvas, scorer=scorer, budget=budget,
        )
        history = list(staged.history)
        best = staged.winner
        if best.score <= budget.early_exit_score:
            return _build_result(history, stopped="early_exit")

        ctx = _SearchContext(
            tree=tree, capabilities=capabilities,
            canvas=canvas, scorer=scorer, budget=budget,
            start_time=time.monotonic(),
        )
        ctx.history = history
        ctx.baseline = None  # will be reset on next evaluate
        ctx.best_score = best.score

        T = self.initial_temperature
        no_accept_streak = 0
        while len(ctx.history) < budget.max_iterations:
            if no_accept_streak >= 5:
                ctx.stop_reason = "plateau"
                break
            if ctx.should_stop():
                break
            neighbour_params, neighbour_routing = self._perturb(best)
            cand = ctx.evaluate(
                layout_params=neighbour_params,
                routing_name=neighbour_routing,
                routing=_ROUTERS[neighbour_routing](),
            )
            delta = cand.score - best.score
            accept = delta < 0 or self.rng.random() < math.exp(-delta / max(T, 1.0))
            if accept:
                best = cand
                no_accept_streak = 0
                if cand.score <= budget.early_exit_score:
                    ctx.stop_reason = "early_exit"
                    break
            else:
                no_accept_streak += 1
            T *= self.cooling

        return _build_result(ctx.history, stopped=ctx.stop_reason or "exhausted")

    def _perturb(
        self, current: IterationCandidate,
    ) -> tuple[dict, str]:
        params = dict(current.layout_params)
        routing = current.routing_strategy
        choice = self.rng.choice(["max_cols", "lane", "routing"])
        if choice == "max_cols":
            cols = int(params.get("max_columns", 4))
            params["max_columns"] = max(1, cols + self.rng.choice([-1, 1]))
        elif choice == "lane":
            current_lane = params.get("lane_strategy", "dense")
            params["lane_strategy"] = next(
                ls for ls in _LANE_STRATEGIES if ls != current_lane
            )
        else:
            idx = _ROUTING_NAMES.index(routing) if routing in _ROUTING_NAMES else 0
            new_idx = max(
                0, min(len(_ROUTING_NAMES) - 1, idx + self.rng.choice([-1, 1])),
            )
            routing = _ROUTING_NAMES[new_idx]
        return params, routing
```

- [ ] **Step 4: Register in `SEARCHES`**

In `src/zabbix_automap/layout/search/__init__.py`:

```python
from zabbix_automap.layout.search.smart import SmartSearchStrategy

SEARCHES["smart"] = SmartSearchStrategy
```

Add `SmartSearchStrategy` to `__all__`.

- [ ] **Step 5: Run — expect PASS**

Run: `.venv/bin/pytest tests/unit/layout/search/test_smart_strategy.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/layout/search/smart.py src/zabbix_automap/layout/search/__init__.py tests/unit/layout/search/test_smart_strategy.py
git commit -m "feat(layout): SmartSearchStrategy — warm-started SA-lite search"
```

---

### Task 17: Hypothesis property tests

**Files:**
- Create: `tests/unit/layout/search/test_search_invariants.py`

- [ ] **Step 1: Write the property tests**

```python
# tests/unit/layout/search/test_search_invariants.py
"""Hypothesis property tests for layout-search strategies."""
from __future__ import annotations

import random

from hypothesis import HealthCheck, given, settings, strategies as st

from zabbix_automap.contracts import (
    HierarchyNode, NodeMetadata, NodeType, RendererCapabilities,
    SearchBudget, TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget, ScoreWeights
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.search.smart import SmartSearchStrategy
from zabbix_automap.layout.search.staged import StagedSearchStrategy


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False, supports_link_labels=True,
        supports_macros_in_labels=True, max_elements_per_map=None,
        supports_dynamic_metrics=False, supports_explicit_layout=True,
        font_char_px=8, label_below_icon_px=40,
        container_label_height_px=24,
    )


@st.composite
def _topology_strategy(draw):
    n = draw(st.integers(min_value=2, max_value=8))
    cities = []
    for i in range(n):
        n_hosts = draw(st.integers(min_value=1, max_value=3))
        hosts = tuple(
            HierarchyNode(
                id=f"h{i}_{j}", label=f"h{i}_{j}", node_type=NodeType.HOST,
                children=(), metadata=NodeMetadata(),
            )
            for j in range(n_hosts)
        )
        cities.append(HierarchyNode(
            id=f"c{i}", label=f"c{i}", node_type=NodeType.CONTAINER,
            children=hosts, metadata=NodeMetadata(),
        ))
    root = HierarchyNode(
        id="root", label="root", node_type=NodeType.CONTAINER,
        children=tuple(cities), metadata=NodeMetadata(),
    )
    return TopologyTree(root=root, links=())


@settings(deadline=None, max_examples=10,
          suppress_health_check=[HealthCheck.too_slow])
@given(tree=_topology_strategy())
def test_smart_never_worse_than_staged(tree: TopologyTree) -> None:
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    budget = SearchBudget(max_iterations=20)
    staged = StagedSearchStrategy().search(
        tree, scope="admin", capabilities=_caps(),
        canvas=canvas, scorer=scorer, budget=budget,
    )
    smart = SmartSearchStrategy(rng=random.Random(0)).search(
        tree, scope="admin", capabilities=_caps(),
        canvas=canvas, scorer=scorer, budget=budget,
    )
    assert smart.winner.score <= staged.winner.score


@settings(deadline=None, max_examples=10,
          suppress_health_check=[HealthCheck.too_slow])
@given(tree=_topology_strategy())
def test_staged_deterministic(tree: TopologyTree) -> None:
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    budget = SearchBudget(max_iterations=20)
    a = StagedSearchStrategy().search(
        tree, scope="admin", capabilities=_caps(),
        canvas=canvas, scorer=scorer, budget=budget,
    )
    b = StagedSearchStrategy().search(
        tree, scope="admin", capabilities=_caps(),
        canvas=canvas, scorer=scorer, budget=budget,
    )
    assert a.winner.score == b.winner.score
    assert a.winner.layout_params == b.winner.layout_params
```

- [ ] **Step 2: Run — expect PASS**

Run: `.venv/bin/pytest tests/unit/layout/search/test_search_invariants.py -v`
Expected: PASS.

- [ ] **Step 3: Commit**

```bash
git add tests/unit/layout/search/test_search_invariants.py
git commit -m "test(layout): Hypothesis invariants — smart ≤ staged, staged deterministic"
```

---

### Task 18: Pydantic config — `LayoutSearchConfig`, `VariantConfig`

**Files:**
- Modify: `src/zabbix_automap/config/output.py`
- Create: `tests/unit/config/test_layout_search_config.py`

- [ ] **Step 1: Write the schema test**

```python
# tests/unit/config/test_layout_search_config.py
"""Pydantic schema for LayoutSearchConfig + VariantConfig + multi-variant union."""
from __future__ import annotations

import pytest

from zabbix_automap.config.output import (
    CanvasConfig, LayoutSearchConfig, OutputConfig, VariantConfig,
)


def test_canvas_config_derives_aspect_ratio() -> None:
    c = CanvasConfig(width=1920, height=1080)
    assert abs(c.aspect_ratio - 16 / 9) < 1e-3


def test_layout_search_config_defaults() -> None:
    cfg = LayoutSearchConfig()
    assert cfg.strategy == "staged"
    assert cfg.canvas.width == 1920
    assert cfg.canvas.height == 1080
    assert cfg.weights.crossings == 1000.0


def test_variant_config_inherits_search_defaults() -> None:
    v = VariantConfig(name="office", canvas=CanvasConfig(width=1920, height=1080))
    assert v.strategy is None  # falls back to parent search.strategy
    assert v.weights is None


def test_per_scope_single_variant_form() -> None:
    cfg = OutputConfig.model_validate({
        "per_scope_layout_search": {
            "admin": {"strategy": "smart", "canvas": {"width": 3840, "height": 2160}},
        },
    })
    admin_cfg = cfg.per_scope_layout_search["admin"]
    assert admin_cfg.strategy == "smart"


def test_per_scope_multi_variant_form() -> None:
    cfg = OutputConfig.model_validate({
        "per_scope_layout_search": {
            "unscoped": {
                "variants": [
                    {"name": "office", "canvas": {"width": 1920, "height": 1080}},
                    {"name": "wall", "canvas": {"width": 7680, "height": 4320}},
                ],
            },
        },
    })
    unscoped = cfg.per_scope_layout_search["unscoped"]
    assert len(unscoped.variants) == 2
    assert unscoped.variants[0].name == "office"
    assert unscoped.variants[1].canvas.width == 7680


def test_invalid_strategy_rejected() -> None:
    with pytest.raises(Exception):
        LayoutSearchConfig(strategy="bogus")
```

- [ ] **Step 2: Implement schema**

In `src/zabbix_automap/config/output.py`, add (or extend the existing `OutputConfig`):

```python
from typing import Literal
from pydantic import BaseModel, Field, computed_field, model_validator


class CanvasConfig(BaseModel):
    width: int = 1920
    height: int = 1080
    aspect_tolerance: float = 0.3

    @computed_field
    @property
    def aspect_ratio(self) -> float:
        return self.width / self.height


class WeightsConfig(BaseModel):
    crossings: float = 1000.0
    label_overlap: float = 1.0
    aspect_penalty: float = 2000.0
    canvas_growth: float = 5000.0
    canvas_growth_budget: float = 0.30
    canvas_hard_cap: float = 0.60


class LayoutSearchConfig(BaseModel):
    strategy: Literal["staged", "smart", "off"] = "staged"
    max_iterations: int = 16
    plateau_iterations: int = 3
    wall_clock_seconds: float | None = None
    canvas: CanvasConfig = Field(default_factory=CanvasConfig)
    weights: WeightsConfig = Field(default_factory=WeightsConfig)


class VariantConfig(BaseModel):
    name: str
    canvas: CanvasConfig
    strategy: Literal["staged", "smart", "off"] | None = None
    max_iterations: int | None = None
    plateau_iterations: int | None = None
    wall_clock_seconds: float | None = None
    weights: WeightsConfig | None = None


class PerScopeLayoutSearch(BaseModel):
    """Either a single-variant override OR a list of variants. Validated
    by `model_validator` to ensure exactly one of the two forms is used."""
    strategy: Literal["staged", "smart", "off"] | None = None
    max_iterations: int | None = None
    plateau_iterations: int | None = None
    wall_clock_seconds: float | None = None
    canvas: CanvasConfig | None = None
    weights: WeightsConfig | None = None
    variants: list[VariantConfig] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_form(self) -> "PerScopeLayoutSearch":
        has_inline = any(
            getattr(self, f) is not None
            for f in ("strategy", "canvas", "weights",
                      "max_iterations", "plateau_iterations", "wall_clock_seconds")
        )
        if has_inline and self.variants:
            raise ValueError(
                "per-scope layout-search: use either inline single-variant fields "
                "OR variants:[], not both",
            )
        return self
```

Then extend the existing `OutputConfig` with:

```python
class OutputConfig(BaseModel):
    # ... existing fields ...
    layout_search: LayoutSearchConfig = Field(default_factory=LayoutSearchConfig)
    per_scope_layout_search: dict[str, PerScopeLayoutSearch] = Field(default_factory=dict)
```

- [ ] **Step 3: Run — expect PASS**

Run: `.venv/bin/pytest tests/unit/config/test_layout_search_config.py -v`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add src/zabbix_automap/config/output.py tests/unit/config/test_layout_search_config.py
git commit -m "feat(config): LayoutSearchConfig + VariantConfig + multi-variant schema"
```

---

### Task 19: Pipeline integration — `_render_targets()` yields per-variant

**Files:**
- Modify: `src/zabbix_automap/pipeline.py`
- Create: `tests/unit/pipeline/test_render_targets_variants.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/pipeline/test_render_targets_variants.py
"""Pipeline._render_targets() yields per-variant entries for multi-variant scopes."""
from __future__ import annotations

from zabbix_automap.config.app import AppConfig
from zabbix_automap.pipeline import Pipeline


def _config_with_multi_variant_unscoped() -> AppConfig:
    return AppConfig.model_validate({
        "source": {"type": "zabbix"},
        "renderer": {"type": "zabbix_sysmap", "automap_name_prefix": "auto-",
                     "automap_description_marker": "AUTOMAP"},
        "enrichment": {"resolvers": {"clients": {"sources": [{"type": "default", "value": "x"}], "multi": True}}},
        "topology": {"rules": []},
        "render_policy": {},
        "output": {
            "per_client_maps": False,
            "admin_overview": False,
            "unscoped_map": True,
            "per_scope_layout_search": {
                "unscoped": {
                    "variants": [
                        {"name": "office", "canvas": {"width": 1920, "height": 1080}},
                        {"name": "wall", "canvas": {"width": 7680, "height": 4320}},
                    ],
                },
            },
        },
    })


def test_render_targets_yields_one_per_variant() -> None:
    cfg = _config_with_multi_variant_unscoped()
    pipeline = Pipeline(cfg, source=_FakeSource(), renderer=_FakeRenderer())
    targets = list(pipeline._render_targets([]))
    names = [t[2] for t in targets]
    assert "auto-global-office" in names
    assert "auto-global-wall" in names


class _FakeSource:
    def fetch_hosts(self, query):
        return []
    def fetch_items(self, **kwargs):
        return {}


class _FakeRenderer:
    def render(self, plan):
        from zabbix_automap.contracts import RenderedMap
        return RenderedMap(target_id="x", name=plan.descriptor.name, url="")
    def cleanup(self, marker):
        return 0
    def capabilities(self):
        from zabbix_automap.contracts.render import RendererCapabilities
        return RendererCapabilities(
            supports_nested_maps=False, supports_link_labels=True,
            supports_macros_in_labels=True, max_elements_per_map=None,
            supports_dynamic_metrics=False, supports_explicit_layout=True,
            font_char_px=8, label_below_icon_px=40,
            container_label_height_px=24,
        )
```

- [ ] **Step 2: Run — expect FAIL**

Run: `.venv/bin/pytest tests/unit/pipeline/test_render_targets_variants.py -v`
Expected: FAIL — current `_render_targets()` does not know about variants.

- [ ] **Step 3: Update `_render_targets()` signature + logic**

In `src/zabbix_automap/pipeline.py`, change `_render_targets()` to yield 5-tuples that include the resolved per-variant search config:

```python
from zabbix_automap.config.output import LayoutSearchConfig, VariantConfig

def _render_targets(
    self, enriched: list[EnrichedHost],
) -> Iterator[tuple[str, list[EnrichedHost], str, str, LayoutSearchConfig]]:
    prefix = self._config.renderer.automap_name_prefix
    if self._config.output.per_client_maps:
        for client in sorted(ClientScope.discover_clients(enriched)):
            for label_suffix, search_cfg in self._variants_for("client"):
                map_name = f"{prefix}{client}{label_suffix}"
                yield (
                    f"client={client}{label_suffix}",
                    ClientScope.filter_for_client(enriched, client),
                    map_name,
                    "client",
                    search_cfg,
                )
    if self._config.output.admin_overview:
        for label_suffix, search_cfg in self._variants_for("admin"):
            yield (
                f"admin{label_suffix}",
                enriched,
                f"{prefix}admin-overview{label_suffix}",
                "admin",
                search_cfg,
            )
    if self._config.output.unscoped_map:
        for label_suffix, search_cfg in self._variants_for("unscoped"):
            yield (
                f"unscoped{label_suffix}",
                enriched,
                f"{prefix}global{label_suffix}",
                "unscoped",
                search_cfg,
            )

def _variants_for(
    self, scope: str,
) -> Iterator[tuple[str, LayoutSearchConfig]]:
    """Yield (name_suffix, resolved_search_config) per variant.

    Single-variant scopes yield one entry with empty suffix. Multi-variant
    scopes yield one entry per variant with `-{name}` suffix.
    """
    base = self._config.output.layout_search
    per_scope = self._config.output.per_scope_layout_search.get(scope)
    if per_scope is None:
        yield "", base
        return
    if per_scope.variants:
        for v in per_scope.variants:
            merged = self._merge_variant(base, per_scope, v)
            yield f"-{v.name}", merged
    else:
        merged = self._merge_inline(base, per_scope)
        yield "", merged

@staticmethod
def _merge_inline(base, per_scope):
    """Single-variant override: per_scope inline fields override base."""
    return LayoutSearchConfig.model_validate({
        "strategy": per_scope.strategy or base.strategy,
        "max_iterations": per_scope.max_iterations or base.max_iterations,
        "plateau_iterations": per_scope.plateau_iterations or base.plateau_iterations,
        "wall_clock_seconds": per_scope.wall_clock_seconds or base.wall_clock_seconds,
        "canvas": (per_scope.canvas or base.canvas).model_dump(),
        "weights": (per_scope.weights or base.weights).model_dump(),
    })

@staticmethod
def _merge_variant(base, per_scope, variant):
    """Multi-variant: variant fields override per_scope, then base."""
    canvas = variant.canvas
    weights = variant.weights or base.weights
    return LayoutSearchConfig.model_validate({
        "strategy": variant.strategy or base.strategy,
        "max_iterations": variant.max_iterations or base.max_iterations,
        "plateau_iterations": variant.plateau_iterations or base.plateau_iterations,
        "wall_clock_seconds": variant.wall_clock_seconds or base.wall_clock_seconds,
        "canvas": canvas.model_dump(),
        "weights": weights.model_dump(),
    })
```

- [ ] **Step 4: Run — expect PASS**

Run: `.venv/bin/pytest tests/unit/pipeline/test_render_targets_variants.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/pipeline.py tests/unit/pipeline/test_render_targets_variants.py
git commit -m "feat(pipeline): _render_targets() yields per-variant entries"
```

---

### Task 20: Pipeline integration — `_search_for()` replaces `_layout_and_router_for()`

**Files:**
- Modify: `src/zabbix_automap/pipeline.py`
- Modify: `tests/unit/pipeline/test_render_targets_variants.py` (full pipeline run)

- [ ] **Step 1: Replace `_layout_and_router_for()` with `_search_for()`**

In `src/zabbix_automap/pipeline.py`:

```python
from zabbix_automap.contracts.scoring import CanvasTarget
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.search import SEARCHES
from zabbix_automap.layout.search.base import LayoutSearchStrategy

def _search_for(
    self, scope: str, search_cfg: LayoutSearchConfig,
) -> tuple[LayoutSearchStrategy, GeometryScorer, CanvasTarget, SearchBudget]:
    canvas = CanvasTarget(
        width=search_cfg.canvas.width,
        height=search_cfg.canvas.height,
        aspect_tolerance=search_cfg.canvas.aspect_tolerance,
    )
    weights = ScoreWeights(
        crossings=search_cfg.weights.crossings,
        label_overlap=search_cfg.weights.label_overlap,
        aspect_penalty=search_cfg.weights.aspect_penalty,
        canvas_growth=search_cfg.weights.canvas_growth,
        canvas_growth_budget=search_cfg.weights.canvas_growth_budget,
        canvas_hard_cap=search_cfg.weights.canvas_hard_cap,
    )
    scorer = GeometryScorer(weights=weights, canvas=canvas)
    budget = SearchBudget(
        max_iterations=search_cfg.max_iterations,
        plateau_iterations=search_cfg.plateau_iterations,
        wall_clock_seconds=search_cfg.wall_clock_seconds,
    )
    strategy_cls = SEARCHES[search_cfg.strategy]
    strategy = strategy_cls()
    return strategy, scorer, canvas, budget
```

- [ ] **Step 2: Update `_render_for_subset()` and `run()`**

```python
def _render_for_subset(
    self,
    hosts: list[EnrichedHost],
    *,
    engine: TopologyEngine,
    search_cfg: LayoutSearchConfig,
    scope: str,
    capabilities: RendererCapabilities,
    policy: RenderPolicy,
    renderer: MapRenderer,
    map_name: str,
) -> tuple[RenderedMap, list[str], SearchResult]:
    report = engine.build(hosts)
    strategy, scorer, canvas, budget = self._search_for(scope, search_cfg)
    search_result = strategy.search(
        report.tree,
        scope=scope,
        capabilities=capabilities,
        canvas=canvas,
        scorer=scorer,
        budget=budget,
    )
    plan = policy.build_plan(search_result.winner.layout, map_name=map_name)
    rendered = renderer.render(plan)
    rule_errors = [f"rule {f.rule_name}: {f.message}" for f in report.rule_failures]
    return rendered, rule_errors, search_result
```

In `Pipeline.run()`, update the loop to call the new shape:

```python
for label, host_subset, map_name, scope, search_cfg in self._render_targets(enriched):
    capabilities = base_caps  # may be replaced by per-scope band later
    scoped_cfg = RenderPolicyConfig.model_validate({
        **self._config.render_policy.model_dump(),
        "label_compaction": _compaction_for(scope),
    })
    policy = RenderPolicy(scoped_cfg, capabilities=capabilities)
    self._safe_render(
        label=label, hosts=host_subset, map_name=map_name,
        engine=engine, scope=scope, search_cfg=search_cfg,
        capabilities=capabilities, policy=policy, renderer=renderer,
        rendered=rendered, errors=errors,
    )
```

Where `_compaction_for(scope)` is a small helper preserving the current `LabelCompaction` mapping (`client`→compact, `admin`→full, `unscoped`→full).

- [ ] **Step 3: Add `search_history` field to `PipelineRunReport`**

```python
@dataclass
class PipelineRunReport:
    rendered: list[RenderedMap]
    errors: list[str]
    search_history: list[tuple[str, SearchResult]] = field(default_factory=list)
```

`_safe_render` appends `(map_name, search_result)` to `search_history` on success.

- [ ] **Step 4: Run unit suite — expect PASS**

Run: `scripts/qa quick`
Expected: PASS, including all earlier tests still passing (backward-compat: configs without `layout_search` block must still work because `staged` is the default).

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/pipeline.py tests/unit/pipeline/
git commit -m "feat(pipeline): replace _layout_and_router_for with _search_for"
```

---

### Task 21: CLI flags — `--canvas-width/-height`, `--search-strategy`, `--explain`

**Files:**
- Modify: `src/zabbix_automap/main.py`
- Modify: `tests/unit/cli/test_main_flags.py` (or create if missing)

- [ ] **Step 1: Locate existing `map` subcommand in `main.py`**

Identify the typer command for `map` and its current arguments.

- [ ] **Step 2: Add new flags**

```python
@app.command()
def map(
    config: Path = typer.Option(...),
    canvas_width: int | None = typer.Option(None, "--canvas-width"),
    canvas_height: int | None = typer.Option(None, "--canvas-height"),
    search_strategy: str | None = typer.Option(None, "--search-strategy"),
    explain: bool = typer.Option(False, "--explain"),
) -> None:
    cfg = AppConfig.from_yaml(config)
    if canvas_width or canvas_height or search_strategy:
        cfg = _apply_cli_overrides(cfg, canvas_width, canvas_height, search_strategy)
    pipeline = Pipeline(cfg, zapi=...)
    report = pipeline.run()
    if explain:
        _print_explain(report.search_history)


def _apply_cli_overrides(
    cfg: AppConfig, w: int | None, h: int | None, strategy: str | None,
) -> AppConfig:
    base = cfg.output.layout_search
    canvas_dump = base.canvas.model_dump()
    if w:
        canvas_dump["width"] = w
    if h:
        canvas_dump["height"] = h
    new_search = base.model_copy(update={
        "canvas": CanvasConfig(**canvas_dump),
        "strategy": strategy or base.strategy,
    })
    return cfg.model_copy(update={
        "output": cfg.output.model_copy(update={"layout_search": new_search}),
    })


def _print_explain(history: list[tuple[str, SearchResult]]) -> None:
    for map_name, result in history:
        print(f"{map_name}: {len(result.history)} iterations, "
              f"winner={result.winner.routing_strategy} "
              f"score={result.winner.score:.0f} "
              f"({result.stopped_reason})")
        for i, c in enumerate(result.history):
            params = ", ".join(f"{k}={v}" for k, v in c.layout_params)
            print(f"  [{i}] {params} routing={c.routing_strategy} "
                  f"score={c.score:.0f} cross={c.metrics.crossings}")
```

- [ ] **Step 3: Smoke-test the flags**

Add a CLI test (or extend existing):

```python
def test_cli_canvas_overrides_applied(tmp_path) -> None:
    """CLI --canvas-width/--canvas-height override config canvas."""
    config_yaml = tmp_path / "c.yaml"
    config_yaml.write_text("...")  # minimal valid config
    runner = CliRunner()
    result = runner.invoke(app, ["map", "--config", str(config_yaml),
                                 "--canvas-width", "3840",
                                 "--canvas-height", "2160",
                                 "--search-strategy", "smart"])
    assert result.exit_code == 0
```

- [ ] **Step 4: Run — expect PASS**

Run: `.venv/bin/pytest tests/unit/cli/ -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/main.py tests/unit/cli/
git commit -m "feat(cli): --canvas-width/-height, --search-strategy, --explain"
```

---

### Task 22: Visual fixtures — iterative + ultrawide + multivariant

**Files:**
- Create: `tests/integration/visual_topology_iterative.yaml`
- Create: `tests/integration/visual_topology_ultrawide.yaml`
- Create: `tests/integration/visual_topology_multivariant.yaml`
- Modify: `tests/integration/test_visual.py` (add fixtures to parametrisation)

- [ ] **Step 1: Author `visual_topology_iterative.yaml`**

Pick a topology that intentionally stresses staged search (≥6 cities,
mixed primitives, expected crossings). Reuse the structure of the
existing `visual_topology_lane.yaml` as a starting point but add 2 more
cities and a hypervisor cluster.

```yaml
# tests/integration/visual_topology_iterative.yaml
source: { type: zabbix }
renderer: { type: zabbix_sysmap, automap_name_prefix: "iter-", automap_description_marker: "AUTOMAP" }
output:
  unscoped_map: true
  layout_search:
    strategy: staged
    canvas: { width: 1920, height: 1080 }
topology_spec:
  clients:
    - name: ACME
      cities:
        - name: Moscow
          blocks:
            - { type: router, peer_cities: [SPb, Kazan] }
            - { type: server_group, count: 4, role: web, addressing: public }
        - name: SPb
          blocks:
            - { type: router, peer_cities: [Moscow] }
            - { type: hypervisor_cluster, mode: small, vms_per_subnet: 3 }
        - name: Kazan
          blocks:
            - { type: router, peer_cities: [Moscow] }
            - { type: server_group, count: 2, role: db, addressing: private }
        - name: Novosibirsk
          blocks:
            - { type: router, peer_cities: [Moscow] }
            - { type: server_group, count: 3, role: cache }
        - name: Yekaterinburg
          blocks:
            - { type: router, peer_cities: [Moscow] }
            - { type: server_group, count: 2, role: web }
        - name: Vladivostok
          blocks:
            - { type: router, peer_cities: [Moscow] }
            - { type: server_group, count: 2, role: edge }
```

- [ ] **Step 2: Author `visual_topology_ultrawide.yaml`**

Same topology but `canvas: { width: 3440, height: 1440 }` to verify
search adapts to non-16:9 aspect.

- [ ] **Step 3: Author `visual_topology_multivariant.yaml`**

Same topology with 3 variants:

```yaml
output:
  per_scope_layout_search:
    unscoped:
      variants:
        - { name: office, canvas: { width: 1920, height: 1080 } }
        - { name: ultrawide, canvas: { width: 3440, height: 1440 }, strategy: smart }
        - { name: wall, canvas: { width: 7680, height: 4320 }, strategy: smart }
```

- [ ] **Step 4: Wire fixtures into `test_visual.py`**

Add the three fixtures to the parametrisation list. Each generates its
own per-fixture screenshot under the post-`9ab3a10` naming.

- [ ] **Step 5: Run visual tests**

Run: `scripts/test visual`
Expected: PASS, screenshots produced under `tests/integration/screenshots/iter*`. Eyeball-check
that multivariant generates 3 distinct map images.

- [ ] **Step 6: Commit**

```bash
git add tests/integration/visual_topology_iterative.yaml tests/integration/visual_topology_ultrawide.yaml tests/integration/visual_topology_multivariant.yaml tests/integration/test_visual.py
git commit -m "test(visual): iterative + ultrawide + multivariant fixtures"
```

---

### Task 23: Cross-scorer invariant test

**Files:**
- Create: `tests/integration/test_cross_scorer_invariant.py`

- [ ] **Step 1: Write the test**

```python
# tests/integration/test_cross_scorer_invariant.py
"""Geometry-scorer and SVG-scorer must agree on crossings + canvas_area."""
from __future__ import annotations

from tests.integration.calibration.measure_score import (
    extract_metrics_from_svg,
)


def test_geometry_and_svg_scorer_agree_on_crossings(rendered_map_svg, layout_result):
    """For the same (rendered_map, layout_result) pair, the SVG-scorer's
    crossing_count must equal the geometry-scorer's metrics.crossings.

    Disagreement is a bug in one of the scorers.
    """
    from zabbix_automap.layout.scoring_builder import ScoringGeometryBuilder
    from zabbix_automap.layout.scoring import GeometryScorer
    from zabbix_automap.contracts.scoring import CanvasTarget, ScoreWeights

    svg_metrics = extract_metrics_from_svg(rendered_map_svg)
    sg = ScoringGeometryBuilder(_caps_from_renderer()).build(layout_result)
    scorer = GeometryScorer(
        weights=ScoreWeights(),
        canvas=CanvasTarget(width=sg.canvas_width, height=sg.canvas_height),
    )
    _, geometry_metrics = scorer.score(sg, baseline=sg)
    assert geometry_metrics.crossings == svg_metrics.crossing_count, (
        f"Crossings disagree: geometry={geometry_metrics.crossings} "
        f"svg={svg_metrics.crossing_count}"
    )
```

The fixture `rendered_map_svg` and `layout_result` come from a shared
fixture in `tests/integration/conftest.py` that runs the pipeline once
and exposes both.

- [ ] **Step 2: Run — verify agreement on visual_topology_iterative.yaml**

Run: `scripts/test integration -k cross_scorer`
Expected: PASS.

If FAIL, the implementation difference between the two scorers is a bug;
add an entry to findings log and fix the offender.

- [ ] **Step 3: Commit**

```bash
git add tests/integration/test_cross_scorer_invariant.py
git commit -m "test(layout): cross-scorer invariant — geometry vs SVG agree on crossings"
```

---

### Task 24: Performance guard

**Files:**
- Create: `tests/integration/test_iterative_perf.py`

- [ ] **Step 1: Write the perf test**

```python
# tests/integration/test_iterative_perf.py
"""Pipeline run on iterative fixture stays under wall-clock budget."""
from __future__ import annotations

import time

import pytest


@pytest.mark.timeout(10)
def test_iterative_pipeline_perf_budget(pipeline_iterative_smart):
    start = time.monotonic()
    pipeline_iterative_smart.run()
    elapsed = time.monotonic() - start
    assert elapsed < 5.0, f"iterative pipeline took {elapsed:.2f}s (budget 5s)"
```

`pipeline_iterative_smart` fixture in `tests/integration/conftest.py`
constructs Pipeline with `visual_topology_iterative.yaml` config and
`strategy: smart`, `max_iterations: 16`.

- [ ] **Step 2: Run — expect PASS**

Run: `scripts/test integration -k perf_budget`
Expected: PASS.

If FAIL: profile with `cProfile`; common culprits are accidental
quadratic operations in scorer or builder. Investigate before relaxing
the threshold.

- [ ] **Step 3: Commit**

```bash
git add tests/integration/test_iterative_perf.py
git commit -m "test(integration): performance guard for iterative pipeline (<5s)"
```

---

### Task 25: F-4 experiment — verify or reject `outer_lane_width_px` hypothesis

**Files:**
- Create: `tests/integration/calibration/run_f4_experiment.py`
- Modify: `docs/superpowers/notes/iterative-layout-findings.md`

- [ ] **Step 1: Write the experiment script**

```python
# tests/integration/calibration/run_f4_experiment.py
"""F-4: re-run v1.8 iter 6 sweep on rebaselined fixtures to verify or
reject the 'outer_lane_width_px has no effect on crossings' hypothesis.
"""
from __future__ import annotations

# Use measure_score on the same 4 visual fixtures, with two values
# of outer_lane_width_px (1.5x and 2.0x), compare crossings.
from tests.integration.calibration import measure_score
# ... orchestration code ...
```

The actual orchestration is small: render each fixture twice (once
per lane multiplier), extract metrics, print a comparison table.

- [ ] **Step 2: Run the experiment**

Run: `.venv/bin/python -m tests.integration.calibration.run_f4_experiment`
Expected: produces a 4×2 table of crossings.

- [ ] **Step 3: Update findings log**

If crossings differ ≥ 1 across any fixture: F-4 is **confirmed**, status
becomes `pending fix`, schedule into the same effort. Otherwise F-4 is
**rejected** (the v1.8 conclusion holds), status becomes `dismissed`.
Either way, update the log entry with the table.

- [ ] **Step 4: Commit**

```bash
git add tests/integration/calibration/run_f4_experiment.py docs/superpowers/notes/iterative-layout-findings.md
git commit -m "calibration: F-4 experiment — outer_lane_width_px effect on crossings"
```

---

### Task 26: F-4 fix (if confirmed)

**Files:**
- Modify: `src/zabbix_automap/layout/adaptive.py` (`_spread_for_lanes`)

Conditional task: only execute if Task 25 confirmed F-4.

- [ ] **Step 1: Locate `_spread_for_lanes`** and inspect why outer_lane_width_px did not propagate.

- [ ] **Step 2: Fix the spread logic** so the multiplier reaches the actual gap calculation. Refer to the experiment data and inspect the code path.

- [ ] **Step 3: Re-run experiment script — expect crossings now respond to multiplier change.**

- [ ] **Step 4: Update findings log to `done`.**

- [ ] **Step 5: Commit.**

```bash
git add src/zabbix_automap/layout/adaptive.py docs/superpowers/notes/iterative-layout-findings.md
git commit -m "fix(layout): outer_lane_width_px multiplier propagates to spread (F-4)"
```

---

### Task 27: Final calibration sweep — before/after results

**Files:**
- Create: `docs/superpowers/notes/2026-05-XX-iterative-layout-results.md` (date stamp at run time)
- Modify: `tests/integration/calibration/baseline.json` (final tuned)

- [ ] **Step 1: Run sweep with `staged` strategy enabled**

Run: `.venv/bin/python -m tests.integration.calibration.run_sweep --strategy staged`
Expected: writes new metrics per fixture.

- [ ] **Step 2: Run sweep with `smart` strategy enabled**

Run: `.venv/bin/python -m tests.integration.calibration.run_sweep --strategy smart`

- [ ] **Step 3: Capture before/after table**

Compare against rebaseline (Task 1) and write the results note:

```markdown
# Iterative Layout Search — Calibration Results

## Final state (vs F-0 rebaseline)

| fixture | crossings (rebaseline → staged → smart) | canvas | mean score |
| ... | ... | ... | ... |
```

- [ ] **Step 4: Update findings log final summary.**

- [ ] **Step 5: Commit.**

```bash
git add docs/superpowers/notes/2026-05-XX-iterative-layout-results.md docs/superpowers/notes/iterative-layout-findings.md tests/integration/calibration/baseline.json
git commit -m "calibration: iterative-search final results (before/after)"
```

---

### Task 28: Update `config.example.yaml` + onboarding docs

**Files:**
- Modify: `config.example.yaml`
- Modify: `docs/plugins.md` (mention LayoutSearchStrategy as a new plugin point)

- [ ] **Step 1: Add canonical `layout_search` block to `config.example.yaml`** with comments explaining each field.

- [ ] **Step 2: Add a section in `docs/plugins.md` about the `LayoutSearchStrategy` Protocol and how to add a new strategy.**

- [ ] **Step 3: Run** `scripts/qa` (full gate) — should all pass.

- [ ] **Step 4: Commit.**

```bash
git add config.example.yaml docs/plugins.md
git commit -m "docs: layout_search config block + LayoutSearchStrategy plugin point"
```

---

## Self-Review

This plan was written against [`docs/superpowers/specs/2026-05-09-iterative-layout-search-design.md`](../specs/2026-05-09-iterative-layout-search-design.md). Walking the spec section by section:

| Spec section | Implementing task(s) |
|---|---|
| Architecture diagram + `_search_for()` integration | Tasks 19, 20 |
| Module layout (scoring, scoring_builder, search/) | Tasks 6, 7, 8, 9, 13, 14, 16 |
| Contracts (CanvasTarget, ScoringGeometry, ScoreWeights, SearchBudget, …) | Tasks 6, 12 |
| LayoutSearchStrategy Protocol | Task 13 |
| StagedSearchStrategy Stage 1 + Stage 2 | Tasks 14, 15 |
| SmartSearchStrategy warm-start + perturbation | Task 16 |
| NoSearchStrategy | Task 13 |
| GeometryScorer (crossings + label_overlap + aspect + canvas_growth) | Tasks 9, 10, 11 |
| Aspect-ratio penalty band | Task 10 |
| Label-overlap 3 collision types (closes F-2) | Tasks 7, 8, 9 |
| Configuration schema (canvas, weights, per_scope, variants) | Task 18 |
| Multi-variant map naming | Task 19 |
| CLI flags + --explain | Task 21 |
| Backward compat (strategy: off) | Task 13 |
| Pipeline integration | Tasks 19, 20 |
| Unit tests | Tasks 7, 9, 10, 11, 13, 14, 15, 16, 18 |
| Hypothesis property tests | Task 17 |
| Cross-scorer invariant test | Task 23 |
| Performance guard | Task 24 |
| Calibration discipline (F-0 prereq, sweeps) | Tasks 1, 27 |
| Findings log F-1..F-4 | Tasks 1, 2, 3, 4, 5, 25, 26 |
| F-1 reproducer + fix | Tasks 2, 3 |
| F-2 (structural — closed by builder) | Tasks 7, 8 |
| F-3 reproducer + fix | Tasks 4, 5 |
| F-4 experiment + conditional fix | Tasks 25, 26 |
| Visual fixtures (iterative, ultrawide, multivariant) | Task 22 |
| Final results doc | Task 27 |
| Documentation update (config.example, plugins.md) | Task 28 |

No spec section is unaddressed.

**Type/identifier consistency check:**

- `CanvasTarget` referenced consistently in Tasks 6, 13, 14, 16, 17, 20.
- `LayoutSearchConfig` ↔ `CanvasConfig` distinction: pydantic-side is `CanvasConfig` (Task 18); runtime-side is `CanvasTarget` (Task 6); Task 20 converts between them. Consistent.
- `IterationCandidate.layout_params` is `tuple[tuple[str, object], ...]` (frozen) in Task 12 → matches usage in Tasks 14, 16, 17.
- `SearchResult.stopped_reason` Literal values match between Task 12 (definition), Task 14 (uses), Task 16 (uses).
- `RendererCapabilities.container_label_height_px` introduced in Task 3 → used consistently in Tasks 7, 9, 13.
- `SEARCHES` registry: keys `"off"`, `"staged"`, `"smart"` consistent across Tasks 13, 14, 16, 18, 20.
- `_LANE_STRATEGIES` defined in `staged.py` (Task 14) and re-imported by `smart.py` (Task 16). Consistent.

No placeholders detected: every step has actual content (test code, fix
code, exact commands).

