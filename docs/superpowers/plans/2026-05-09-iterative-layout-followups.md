# Iterative Layout — Followup Stabilization Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the P1/P2 findings (F-5, F-6, F-8) and review-noted minor observations from the just-merged iterative-layout-search work, so the iterative pipeline runs without defensive workarounds and `smart` strategy can be promoted to a recommended production option.

**Architecture context:** Iterative search is shipped on `main` (merge `ec2e502`, hotfix `78a4469`). Mean calibration score 22,250 → 2,750 (-87.6%). `staged` is the production default. `smart` is opt-in but blocked from broader recommendation by F-6 (non-determinism). Three structural debts remain in the layout/search code paths.

**Tech Stack:** Python 3.11+, mypy strict, no-suppressions policy. Testing via `pytest` + `hypothesis` (existing).

**Spec / context:** [`docs/superpowers/notes/iterative-layout-findings.md`](../notes/iterative-layout-findings.md) (F-5 .. F-8 entries) and [`docs/superpowers/notes/2026-05-09-iterative-layout-results.md`](../notes/2026-05-09-iterative-layout-results.md) (calibration baseline).

**Branch:** `fix/iterative-layout-followups` off `main`.

**Discipline:** Same TDD pattern as the original plan — failing reproducer / regression test first, then fix, then green. No suppressions.

---

## File Structure

| File | Action | Responsibility |
|---|---|---|
| `src/zabbix_automap/layout/adaptive.py` | Modify | F-5: stop mutating input tree in `compute()`; F-8: split `_compute_size` into helpers |
| `src/zabbix_automap/layout/search/staged.py` | Modify | F-5: remove the deepcopy workaround in `_SearchContext.evaluate()` once `compute()` is non-mutating |
| `src/zabbix_automap/layout/search/smart.py` | Modify | F-6: derive a default deterministic seed from canvas + topology; document the `rng=` escape hatch |
| `src/zabbix_automap/layout/search/no_search.py` | Modify | Minor: align `astar_host_threshold` default with `OutputConfig` (or remove the constructor default to force callers to pass it) |
| `src/zabbix_automap/pipeline.py` | Modify | Minor: replace `or` with `is not None` guards in `_merge_inline` / `_merge_variant` so `0` doesn't silently fall through |
| `src/zabbix_automap/pipeline.py` | Modify | Minor: cache `engine.build(hosts)` per-scope so multi-variant scopes reuse one TopologyTree |
| `tests/unit/layout/test_compute_no_mutation.py` | Create | F-5 reproducer: assert tree input → output isomorphism |
| `tests/unit/layout/scoring/test_smart_seeded_default.py` | Create | F-6 regression test: deterministic SmartSearchStrategy without explicit `rng=` |
| `tests/unit/pipeline/test_engine_build_cache.py` | Create | Regression test: `engine.build()` called once per scope, not once per variant |
| `docs/superpowers/notes/iterative-layout-findings.md` | Modify | Flip F-5 / F-6 / F-8 status to `done` with resolutions |

---

## Tasks

### Task 1: F-5 reproducer — `compute()` must not mutate input tree

**Files:**
- Create: `tests/unit/layout/test_compute_no_mutation.py`

This is a TDD reproducer. Today `AdaptiveLayoutAlgorithm.compute()` writes geometry onto the input HierarchyNodes and (for `lane_strategy='reserved'`) populates `metadata.lane_grid`. The test must demonstrate this mutation is observable.

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/layout/test_compute_no_mutation.py
"""F-5 reproducer: AdaptiveLayoutAlgorithm.compute() must not mutate input tree."""
from __future__ import annotations

import copy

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
        container_label_px=24,
    )


def _two_city_tree() -> TopologyTree:
    cities = []
    for i in range(2):
        host = HierarchyNode(
            id=f"h{i}", label=f"h{i}", node_type=NodeType.HOST,
            children=[], metadata=NodeMetadata(),
        )
        cities.append(HierarchyNode(
            id=f"c{i}", label=f"c{i}", node_type=NodeType.CONTAINER,
            children=[host], metadata=NodeMetadata(),
        ))
    root = HierarchyNode(
        id="root", label="root", node_type=NodeType.CONTAINER,
        children=list(cities), metadata=NodeMetadata(),
    )
    return TopologyTree(root=root, links=[])


def test_compute_does_not_mutate_input_tree() -> None:
    """compute() must produce fresh nodes; input tree must remain untouched.

    Without this invariant, callers that re-use the same TopologyTree across
    multiple compute() invocations (StagedSearchStrategy, SmartSearchStrategy)
    accumulate stale geometry + lane_grid metadata between iterations,
    inflating canvases and warping search behaviour. Closed today via
    defensive deepcopy in _SearchContext.evaluate; this test enforces the
    invariant so the deepcopy can be removed.
    """
    tree = _two_city_tree()
    snapshot = copy.deepcopy(tree)
    algo = AdaptiveLayoutAlgorithm(
        lane_strategy="reserved", canvas_strategy="fit_to_content",
    )
    algo.compute(tree, capabilities=_caps())

    # Walk both trees in lockstep and assert structural + metadata equality.
    def _walk(a: HierarchyNode, b: HierarchyNode) -> None:
        assert a.geometry == b.geometry, (
            f"node {a.id}: geometry mutated. before={b.geometry}, after={a.geometry}"
        )
        assert a.metadata.lane_grid == b.metadata.lane_grid, (
            f"node {a.id}: metadata.lane_grid mutated"
        )
        assert a.metadata.extra == b.metadata.extra, (
            f"node {a.id}: metadata.extra mutated"
        )
        assert len(a.children) == len(b.children)
        for ac, bc in zip(a.children, b.children, strict=True):
            _walk(ac, bc)

    _walk(tree.root, snapshot.root)
```

- [ ] **Step 2: Run test — expect FAIL**

```bash
.venv/bin/pytest tests/unit/layout/test_compute_no_mutation.py -v
```

Expected: assertion fails on `geometry mutated` for at least the root container. Confirms F-5.

- [ ] **Step 3: Commit failing test**

```bash
git add tests/unit/layout/test_compute_no_mutation.py
git commit -m "test(layout): F-5 reproducer — compute() must not mutate input tree"
```

---

### Task 2: F-5 fix — `compute()` returns fresh tree

**Files:**
- Modify: `src/zabbix_automap/layout/adaptive.py`

The current `compute()` walks the tree and mutates each node's `geometry` attribute and (in reserved-lane mode) `metadata.lane_grid` / `metadata.extra`. Switch to **building a new tree** inside `compute()`, leaving the input untouched.

There are two reasonable approaches:

1. **Deep-clone at function entry**: `tree = copy.deepcopy(input_tree)` then mutate the clone. Simple but moves the existing deepcopy guard from `_SearchContext.evaluate` into `compute()` itself — no architectural improvement, just relocation.

2. **Output-isolated rewrite**: build new HierarchyNodes carrying the computed geometry, returning them as part of `LayoutResult`. Keeps inputs immutable and produces a fresh tree per compute. More work but the right shape for an iterative caller.

Pick (1) if (2) is too invasive — it still satisfies the F-5 invariant (input stays clean). The deepcopy in `_SearchContext.evaluate` becomes redundant and can be removed in Task 3.

- [ ] **Step 1: Implement the chosen approach**

If approach 1: add `import copy` and at the top of `compute()`:

```python
def compute(self, tree: TopologyTree, *, capabilities: RendererCapabilities) -> LayoutResult:
    # Iterative callers (StagedSearchStrategy, SmartSearchStrategy) re-use the
    # same TopologyTree across many compute() invocations. Earlier in-place
    # mutation accumulated stale geometry + lane reservations between calls.
    # Deep-copying at entry guarantees compute() is referentially transparent
    # over the input tree (F-5).
    tree = copy.deepcopy(tree)
    # ... existing body unchanged ...
```

- [ ] **Step 2: Run F-5 test — expect PASS**

```bash
.venv/bin/pytest tests/unit/layout/test_compute_no_mutation.py -v
```

- [ ] **Step 3: Run full layout suite — expect PASS**

```bash
.venv/bin/pytest tests/unit/layout/ -v
```

- [ ] **Step 4: Commit**

```bash
git add src/zabbix_automap/layout/adaptive.py
git commit -m "fix(layout): compute() no longer mutates input tree (F-5)"
```

---

### Task 3: Remove the deepcopy workaround in `_SearchContext.evaluate`

**Files:**
- Modify: `src/zabbix_automap/layout/search/staged.py`

Now that `compute()` doesn't mutate, the defensive `tree_for_layout = copy.deepcopy(self.tree)` inside `_SearchContext.evaluate` is redundant — drop it.

- [ ] **Step 1: Remove the deepcopy and its explanatory comment**

Locate the block in `staged.py` around line 261-269 and replace:

```python
tree_for_layout = copy.deepcopy(self.tree)
result: LayoutResult = layout_algo.compute(tree_for_layout, capabilities=self.capabilities)
```

with:

```python
result: LayoutResult = layout_algo.compute(self.tree, capabilities=self.capabilities)
```

Also remove the now-unused `import copy` at the top of `staged.py`.

- [ ] **Step 2: Run full search test suite + perf guard**

```bash
.venv/bin/pytest tests/unit/layout/search/ tests/integration/test_iterative_perf.py -v
```

Expected: all tests pass; perf guard should be marginally faster (no per-iteration deepcopy).

- [ ] **Step 3: Run calibration sweep to confirm no behavioral regression**

```bash
.venv/bin/python -m tests.integration.calibration.run_sweep_inmem --strategy staged
```

Expected: same per-fixture crossings as the post-27a baseline (visual_topology=9, lane=2, gap=0, astar=0).

- [ ] **Step 4: Update findings log**

In `docs/superpowers/notes/iterative-layout-findings.md`, set F-5 status `pending` → `done`. Add resolution: `compute() now deep-copies its input at entry; deepcopy guard in _SearchContext.evaluate removed.`

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/layout/search/staged.py docs/superpowers/notes/iterative-layout-findings.md
git commit -m "refactor(layout): drop defensive deepcopy in _SearchContext.evaluate (F-5)"
```

Use `-f` for the findings log.

---

### Task 4: F-6 reproducer — SmartSearchStrategy default RNG must be deterministic

**Files:**
- Create: `tests/unit/layout/scoring/test_smart_seeded_default.py`

Today `SmartSearchStrategy.rng = field(default_factory=random.Random)` time-seeds, so two no-arg constructions produce different perturbation sequences. The fix: derive a deterministic default seed from `(canvas.width, canvas.height, topology_signature)`.

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/layout/scoring/test_smart_seeded_default.py
"""F-6 regression: SmartSearchStrategy() without explicit rng= must be deterministic."""
from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode, NodeMetadata, NodeType, RendererCapabilities,
    SearchBudget, TopologyTree,
)
from zabbix_automap.contracts.scoring import CanvasTarget, ScoreWeights
from zabbix_automap.layout.scoring import GeometryScorer
from zabbix_automap.layout.search.smart import SmartSearchStrategy


def _caps() -> RendererCapabilities:
    return RendererCapabilities(
        supports_nested_maps=False, supports_link_labels=True,
        supports_macros_in_labels=True, max_elements_per_map=None,
        supports_dynamic_metrics=False, supports_explicit_layout=True,
        font_char_px=8, label_below_icon_px=40, container_label_px=24,
    )


def _tree(n: int) -> TopologyTree:
    cities = [
        HierarchyNode(
            id=f"c{i}", label=f"c{i}", node_type=NodeType.CONTAINER,
            children=[HierarchyNode(
                id=f"h{i}", label=f"h{i}", node_type=NodeType.HOST,
                children=[], metadata=NodeMetadata(),
            )],
            metadata=NodeMetadata(),
        )
        for i in range(n)
    ]
    root = HierarchyNode(
        id="root", label="root", node_type=NodeType.CONTAINER,
        children=list(cities), metadata=NodeMetadata(),
    )
    return TopologyTree(root=root, links=[])


def test_smart_default_rng_is_deterministic() -> None:
    """Two SmartSearchStrategy() invocations on identical input must produce
    the same winner. Time-seeded default RNG made smart non-deterministic
    in production; this regression test pins the deterministic-default fix."""
    tree = _tree(6)
    canvas = CanvasTarget(1920, 1080, 0.3)
    scorer = GeometryScorer(weights=ScoreWeights(), canvas=canvas)
    budget = SearchBudget(max_iterations=24)

    a = SmartSearchStrategy().search(
        tree, scope="admin", capabilities=_caps(),
        canvas=canvas, scorer=scorer, budget=budget,
    )
    b = SmartSearchStrategy().search(
        tree, scope="admin", capabilities=_caps(),
        canvas=canvas, scorer=scorer, budget=budget,
    )
    assert a.winner.score == b.winner.score
    assert a.winner.layout_params == b.winner.layout_params
    assert a.winner.routing_strategy == b.winner.routing_strategy
```

- [ ] **Step 2: Run — expect FAIL**

```bash
.venv/bin/pytest tests/unit/layout/scoring/test_smart_seeded_default.py -v
```

Expected: occasional failure (depends on which alternative RNG path was taken). If it passes by chance, run a few more times — at least one run will diverge.

- [ ] **Step 3: Commit failing test**

```bash
git add tests/unit/layout/scoring/test_smart_seeded_default.py
git commit -m "test(layout): F-6 reproducer — SmartSearchStrategy default RNG must be deterministic"
```

---

### Task 5: F-6 fix — derive default seed from canvas + topology signature

**Files:**
- Modify: `src/zabbix_automap/layout/search/smart.py`

Replace the time-seeded `default_factory=random.Random` with a lazy deterministic seed derived from canvas + topology when `search()` is called.

- [ ] **Step 1: Implement deterministic default seed**

```python
import hashlib
import struct

@dataclass
class SmartSearchStrategy:
    name: str = "smart"
    use_cache: bool = True
    rng: random.Random | None = None  # CHANGED: None means "derive from inputs"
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
        rng = self.rng if self.rng is not None else _default_rng(canvas, tree)
        # ... rest of method using `rng` instead of `self.rng` ...


def _default_rng(canvas: CanvasTarget, tree: TopologyTree) -> random.Random:
    """Deterministic seed derived from canvas + topology signature.

    Same (canvas, topology) inputs always yield the same RNG, making
    SmartSearchStrategy reproducible by default. Callers who want
    different exploration paths pass an explicit rng= override.
    """
    sig = hashlib.sha256()
    sig.update(struct.pack("ii", canvas.width, canvas.height))
    sig.update(_topology_signature(tree).encode("utf-8"))
    seed = int.from_bytes(sig.digest()[:8], "big")
    return random.Random(seed)


def _topology_signature(tree: TopologyTree) -> str:
    """Stable string fingerprint of the tree's topology (ids + parent links).

    Geometry is not part of the signature — only structural identity.
    """
    parts: list[str] = []

    def _walk(node: HierarchyNode, path: str) -> None:
        parts.append(f"{path}/{node.id}:{node.node_type.value}")
        for child in node.children:
            _walk(child, f"{path}/{node.id}")

    _walk(tree.root, "")
    parts.append(f"links:{len(tree.links)}")
    return "|".join(parts)
```

Note the import additions and the new helpers.

- [ ] **Step 2: Update the search() body**

Replace every `self.rng.random()` / `self.rng.choice(...)` with `rng.random()` / `rng.choice(...)` (using the local variable). Same for `_perturb`:

```python
def _perturb(
    self, current: IterationCandidate, rng: random.Random,
) -> tuple[_LayoutParams, str]:
    # ... use rng instead of self.rng ...
```

Update the call site in `search()`: `params, routing_name = self._perturb(best, rng=rng)`.

- [ ] **Step 3: Run F-6 test — expect PASS**

```bash
.venv/bin/pytest tests/unit/layout/scoring/test_smart_seeded_default.py -v
```

- [ ] **Step 4: Run all search-related tests**

```bash
.venv/bin/pytest tests/unit/layout/search/ tests/unit/layout/scoring/ -v
```

Expected: all pass. Hypothesis property test (`smart ≤ staged`) still holds.

- [ ] **Step 5: Update findings log**

F-6 status `pending` → `done`. Resolution: `default RNG derived from canvas (width, height) + topology signature; explicit rng= still overrides for callers who want different exploration paths.`

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/layout/search/smart.py docs/superpowers/notes/iterative-layout-findings.md
git commit -m "fix(layout): SmartSearchStrategy default RNG seeded from canvas+topology (F-6)"
```

Use `-f` for findings log.

---

### Task 6: F-8 fix — split `_compute_size` into focused helpers

**Files:**
- Modify: `src/zabbix_automap/layout/adaptive.py`

Pylint flags `_compute_size` as R0914 (33 locals vs 31 allowed). The fat function now juggles regular children, gateways, left-edge, right-edge, right-hinted siblings, padding, container label, etc. Split into helpers.

- [ ] **Step 1: Identify the natural split lines**

Read `_compute_size`. Group locals by responsibility:
- Edge / right-hinted children sizing → `_edge_children_size()`
- Regular grid sizing → `_grid_size()`
- Gateway / bottom-row sizing → `_gateway_size()`
- Container header sizing → already inline; keep
- Final inner_w / inner_h composition → keep in `_compute_size`

Each helper returns a small tuple of dimensions (e.g. `(width, height)` or `(width, height, count)`).

- [ ] **Step 2: Refactor**

Extract the helpers, keeping behavior identical. Each helper takes `(node, rects, host_size, root_max_columns, padding, depth)` or a subset; returns dims. The aim is `_compute_size` itself drops to <31 locals.

- [ ] **Step 3: Run full unit + integration suite**

```bash
scripts/qa
```

Expected: full gate now passes (previously stuck at pylint exit 12).

- [ ] **Step 4: Update findings log**

F-8 status `pending` → `done`. Resolution: `_compute_size split into _edge_children_size / _grid_size / _gateway_size helpers; <31 locals each.`

- [ ] **Step 5: Commit**

```bash
git add src/zabbix_automap/layout/adaptive.py docs/superpowers/notes/iterative-layout-findings.md
git commit -m "refactor(layout): split _compute_size into focused helpers (F-8)"
```

---

### Task 7: Minor — align `astar_host_threshold` defaults

**Files:**
- Modify: `src/zabbix_automap/layout/search/no_search.py`

`NoSearchStrategy.__init__` defaults `astar_host_threshold=80`; `OutputConfig.astar_host_threshold` defaults `100`. Pipeline always passes the config value, so the constructor default is dead — but it's a footgun for direct tests.

- [ ] **Step 1: Align**

Either:
- Set `NoSearchStrategy.__init__(astar_host_threshold=100)` to match `OutputConfig`, OR
- Make the param required (no default), forcing all callers to pass it.

The first is less invasive. Pick that.

- [ ] **Step 2: Run no-search tests**

```bash
.venv/bin/pytest tests/unit/layout/search/test_no_search_strategy.py -v
```

If any test relied on the `80` default, update with `astar_host_threshold=80` explicitly to preserve coverage of the boundary, then assert what the test was originally checking.

- [ ] **Step 3: Commit**

```bash
git add src/zabbix_automap/layout/search/no_search.py tests/unit/layout/search/test_no_search_strategy.py
git commit -m "chore(layout): align NoSearchStrategy.astar_host_threshold default with OutputConfig (100)"
```

---

### Task 8: Minor — replace `or` with `is not None` in merge helpers

**Files:**
- Modify: `src/zabbix_automap/pipeline.py`

`_merge_inline` / `_merge_variant` use `per_scope.max_iterations or base.max_iterations`. If a user sets `max_iterations: 0` in YAML (legitimate-looking but invalid), the `or` silently falls through to `base`. Switch to `is not None` and let pydantic catch invalid values.

- [ ] **Step 1: Patch the helpers**

Replace each `or` with explicit `is not None` checks:

```python
@staticmethod
def _merge_inline(base: LayoutSearchConfig, per_scope: PerScopeLayoutSearch) -> LayoutSearchConfig:
    return LayoutSearchConfig.model_validate({
        "strategy": per_scope.strategy if per_scope.strategy is not None else base.strategy,
        "max_iterations": per_scope.max_iterations if per_scope.max_iterations is not None else base.max_iterations,
        "plateau_iterations": per_scope.plateau_iterations if per_scope.plateau_iterations is not None else base.plateau_iterations,
        "wall_clock_seconds": per_scope.wall_clock_seconds if per_scope.wall_clock_seconds is not None else base.wall_clock_seconds,
        "canvas": (per_scope.canvas if per_scope.canvas is not None else base.canvas).model_dump(),
        "weights": (per_scope.weights if per_scope.weights is not None else base.weights).model_dump(),
    })
```

Same shape for `_merge_variant`.

- [ ] **Step 2: Add `Field(ge=1)` constraints to `OutputConfig.LayoutSearchConfig`**

In `src/zabbix_automap/config/output.py`:

```python
class LayoutSearchConfig(BaseModel):
    strategy: Literal["staged", "smart", "off"] = "staged"
    max_iterations: int = Field(default=16, ge=1)
    plateau_iterations: int = Field(default=3, ge=1)
    wall_clock_seconds: float | None = Field(default=None, gt=0)
    # ... rest unchanged ...
```

This makes pydantic reject `0` / negative values at config load time — defence in depth on top of the merge helper fix.

- [ ] **Step 3: Run config tests + pipeline tests**

```bash
.venv/bin/pytest tests/unit/config/ tests/unit/pipeline/ -v
```

- [ ] **Step 4: Commit**

```bash
git add src/zabbix_automap/pipeline.py src/zabbix_automap/config/output.py
git commit -m "fix(pipeline): use 'is not None' in variant merge + reject zero in pydantic"
```

---

### Task 9: Minor — cache `engine.build()` per-scope across variants

**Files:**
- Modify: `src/zabbix_automap/pipeline.py`
- Create: `tests/unit/pipeline/test_engine_build_cache.py`

For multi-variant scopes, `_render_for_subset` currently calls `engine.build(hosts)` once per variant. Same hosts → identical TopologyTree → wasted work. Cache the build result keyed by scope label.

- [ ] **Step 1: Write the regression test**

```python
# tests/unit/pipeline/test_engine_build_cache.py
"""engine.build() should run once per scope, not once per variant."""
from __future__ import annotations

from unittest.mock import MagicMock

# Test gear: build a Pipeline with multi-variant unscoped, count engine.build calls,
# assert it's exactly 1 (not 3 for 3 variants).
# ...
```

Use existing FakeMonitoringSource + CapturingMapRenderer pattern. Wrap the engine in a MagicMock that proxies real calls but counts invocations.

- [ ] **Step 2: Implement the cache**

In `Pipeline.run()`'s loop, group `_render_targets` by scope+host_subset identity, build once, then loop variants. Or use a dict keyed by `id(host_subset)`.

- [ ] **Step 3: Run test + full integration**

```bash
.venv/bin/pytest tests/unit/pipeline/test_engine_build_cache.py tests/integration/ -v
```

- [ ] **Step 4: Commit**

```bash
git add src/zabbix_automap/pipeline.py tests/unit/pipeline/test_engine_build_cache.py
git commit -m "perf(pipeline): cache engine.build() across variants of same scope"
```

---

### Task 10: Final calibration sweep + close-out doc

**Files:**
- Modify: `docs/superpowers/notes/iterative-layout-findings.md`
- Modify: `docs/superpowers/notes/2026-05-09-iterative-layout-results.md`

Re-run the calibration sweep with all fixes landed and update the results doc with the final post-stabilization numbers. Confirm no regression; ideally the deepcopy removal gives a small perf improvement on perf_budget test.

- [ ] **Step 1: Run sweep**

```bash
.venv/bin/python -m tests.integration.calibration.run_sweep_inmem --strategy staged
.venv/bin/python -m tests.integration.calibration.run_sweep_inmem --strategy smart
```

- [ ] **Step 2: Update results doc**

Append a "Post-stabilization (F-5..F-8 closed)" section with the new numbers. Confirm visible improvement (smaller deepcopy overhead) or "behavioral parity, performance improved" if numbers are identical.

- [ ] **Step 3: Update findings log final summary**

```markdown
| F-5 (compute() tree mutation) | done — compute() deep-copies at entry |
| F-6 (smart RNG seed) | done — derived from canvas + topology signature |
| F-7 (use_routing_cache no-op) | done — fixed in main hotfix 78a4469 |
| F-8 (R0914 too many locals) | done — _compute_size split into helpers |
```

Plus a final paragraph: "All findings closed. `staged` and `smart` both deterministic with default args. `--no-cache` honoured. `scripts/qa` (full gate) green."

- [ ] **Step 4: Commit + finalize**

```bash
git add docs/superpowers/notes/
git commit -m "docs: close F-5..F-8 followups; final stabilization results"
```

Use `-f` for the docs files.

---

## Self-Review

This plan covers each P1/P2 finding plus the four minor observations from the final code review. Mapping:

- F-5 (P1 tree mutation) → Tasks 1-3
- F-6 (P2 smart RNG seed) → Tasks 4-5
- F-8 (P2 R0914) → Task 6
- Minor astar_host_threshold mismatch → Task 7
- Minor `or` vs `is not None` → Task 8
- Minor engine.build() per-variant → Task 9
- Final results sweep → Task 10

Latent observations not addressed by this plan:

- **Multi-segment polyline crossing inflation** (`scoring_builder.py:107-113`). Today's routers produce linear sub-link chains so the bug is dormant; only fires if a future router emits Y-shape geometry. Add a one-line comment in scoring_builder noting the assumption — but no code change needed today. Could fold into Task 6 if adjacent.

After all 10 tasks land:
- F-5 / F-6 / F-7 / F-8 all `done`
- `scripts/qa` (full gate) green
- `smart` strategy promotable to recommended production option (F-6 unblocks)
- Mean calibration score remains at -87.6% vs rebaseline (no regression expected)

Estimated effort: ~4-6 hours of focused work, similar shape to the original plan but smaller per-task surface.
