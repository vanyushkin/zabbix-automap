# Topology Follow-ups — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close all 30 review findings from the post-refactor audit through 10 sequential phases (A–J), with QA gates green at every phase boundary and breaking contract changes propagated cleanly across consumers.

**Architecture:** Phase A lays new contracts (single rule registry, `BuildReport`, `NodeMetadata.kind`+`extra`, structured `LinkVisual`); phases B–J consume them in dependency order — topology rules (B), context perf (C), DSL wiring (D), layout (E), render policy (F), renderer (G), enrichment (H), pipeline cleanup (I), property invariants (J). Every phase ends green on `scripts/qa.sh`.

**Tech Stack:** Python 3.11+, pydantic v2 at boundaries, frozen dataclass internally, mypy strict, pytest, playwright (visual), ruff/pylint/bandit/vulture/deptry/pip-audit, 90% coverage required. **NO suppressions allowed.**

**Phasing:** 10 phases (A–J), ~41 tasks. CI green at every phase. Breaking contract changes (NodeMetadata.kind, BuildReport, structured LinkVisual, single rule registry) propagated without back-compat shims — single-codebase migration.

---

## File Structure (target end-state)

### Phase A — Contracts foundation

```
src/zabbix_automap/
├── contracts/
│   ├── topology.py                 # MODIFY: NodeMetadata gains kind, extra
│   └── render.py                   # MODIFY: LinkVisual gains in_metric, out_metric, metric_template; RendererCapabilities gains font fields (E6 prep)
├── topology/
│   ├── engine.py                   # MODIFY: build() returns BuildReport; add RuleFailure
│   └── rules/
│       └── __init__.py             # MODIFY: collapse two registries into RuleSpec
└── pipeline.py                     # MODIFY: drop _PARAMS_FOR; consume BuildReport
tests/
└── unit/
    ├── contracts/
    │   ├── test_topology.py        # MODIFY: kind/extra defaults
    │   └── test_render.py          # MODIFY: structured LinkVisual fields
    └── topology/
        ├── test_engine.py          # MODIFY: assert BuildReport returned, rule_failures populated
        └── test_rules_registry.py  # CREATE
```

### Phase B — Topology rules adopt new contracts

```
src/zabbix_automap/topology/
├── context.py                      # MODIFY: ensure_container URL-encodes label, accepts kind=
└── rules/
    ├── initial_placement.py        # MODIFY: emit kind=field_name on every container
    ├── hypervisor_subnet_subblocks.py  # MODIFY: kind="subnet_subblock", extra["subnet"]=subnet
    ├── localnet_placement.py       # MODIFY: kind="subnet_localnet", read subnet from extra
    ├── router_outer_connectivity.py    # MODIFY: kind="router_localnet" on cloud; _is_inner_router via kind; ancestor filter
    ├── router_inner_placement.py   # (no behaviour change here; now relies on kind via outer rule)
    ├── internet_clouds.py          # MODIFY: kind="internet_cloud" on cloud
    └── router_subnet_references.py # MODIFY: subnet via metadata.extra
tests/unit/topology/rules/
├── test_router_outer_connectivity.py    # MODIFY: ancestor + kind tests
├── test_localnet_placement.py     # MODIFY: subnet via extra test
└── test_router_inner_placement.py # MODIFY: kind-based detection test
```

### Phase C — Topology context perf

```
src/zabbix_automap/topology/
├── context.py                      # MODIFY: maintain _parent_of dict; parent_of O(1)
└── lca.py                          # MODIFY: cache path-to-node across links
tests/unit/topology/
├── test_context_perf.py            # CREATE
└── test_lca.py                     # MODIFY: cache assertion
```

### Phase D — DSL wiring (T7)

```
src/zabbix_automap/
└── pipeline.py                     # MODIFY: _make_rule_entry handles rule: declarative
tests/
├── unit/topology/test_declarative.py  # MODIFY: extend coverage
└── integration/
    └── test_visual.py              # MODIFY: add config_declarative.yaml case
docs/plugins.md                     # MODIFY: declarative rules section
```

### Phase E — Layout

```
src/zabbix_automap/
├── contracts/
│   └── topology.py                 # MODIFY: NodeMetadata gains geometry_hint
├── layout/
│   └── adaptive.py                 # MODIFY: REFERENCE leaf, per-row max, memo, padding-by-depth, geometry_hint, caps font
└── topology/rules/
    └── initial_placement.py        # MODIFY: stamp geometry_hint="bottom" on gateway nodes
tests/unit/layout/
└── test_adaptive_algorithm.py      # MODIFY: property tests for nested containers
```

### Phase F — Render policy cleanup

```
src/zabbix_automap/
├── config/
│   └── render_policy.py            # MODIFY: LinkVisualSpec gains metric_template
├── render_policy/
│   ├── policy.py                   # MODIFY: emit structured LinkVisual; drop None branch
│   ├── templating.py               # MODIFY: coerce None/"" to ""
│   └── defaults.py                 # MODIFY: link rules use metric_template "${in}\n${out}"
└── renderers/
    └── zabbix_sysmap.py            # MODIFY: substitute metric_template; drop dead None branch
tests/unit/render_policy/
├── test_templating.py              # MODIFY: None coercion test
└── test_policy.py                  # MODIFY: structured LinkVisual asserted
```

### Phase G — Renderer (Zabbix sysmap)

```
src/zabbix_automap/
├── contracts/
│   └── render.py                   # MODIFY: supports_nested_maps default False
└── renderers/
    └── zabbix_sysmap.py            # MODIFY: prefetch images; race-safe upsert; cleanup AND; drop SELEM_MAP
tests/unit/renderers/
└── test_zabbix_sysmap.py           # MODIFY: prefetch + race-safe + cleanup AND tests
docs/architecture.md                # MODIFY: known-limitations section (Z5)
```

### Phase H — Enrichment

```
src/zabbix_automap/
├── contracts/
│   └── enriched.py                 # MODIFY: peers becomes ResolvedField[frozenset[str]]
├── enrichment/
│   ├── peers.py                    # DELETE
│   └── pipeline.py                 # MODIFY: drop peer_resolver, add peers_resolver: FieldResolver; warn on coerce; ResolvedExtras helper
└── topology/rules/
    └── internet_peer_links.py      # MODIFY: iterate peers.value (frozenset)
tests/unit/enrichment/
└── test_pipeline.py                # MODIFY: peers via FieldResolver multi; warn on coerce
```

### Phase I — Pipeline cleanup

```
src/zabbix_automap/
└── pipeline.py                     # MODIFY: extract _render_targets; narrow exception tuple
tests/unit/
└── test_pipeline.py                # MODIFY: assertion for narrow exceptions
```

### Phase J — Tests + property invariants

```
tests/unit/topology/
└── test_invariants.py              # CREATE
scripts/
└── qa.sh                           # MODIFY: append visual smoke
docs/
└── architecture.md                 # MODIFY: definition-of-done checklist
```

---

## Phase A — Contracts foundation

**Orientation.** Phase A introduces every contract change the rest of the plan consumes. After A1 the rules registry uses a single `RuleSpec` struct (touched by Phase B and Phase D). After A2 every caller of `TopologyEngine.build()` must extract `report.tree` (touched by Phase I and Phase J). After A3 `NodeMetadata` carries `kind` and `extra` fields (touched by every phase B rule, plus phases E, F, J). After A4 `LinkVisual` is structured (touched by phases F and G). Nothing in B–J can begin until A5 lands and `scripts/qa.sh` is green.

### Task A.1 — Single `RuleSpec` rule registry

**Files:**
- Modify: `src/zabbix_automap/topology/rules/__init__.py:1-68` (collapse `RULES: dict[str, type[TopologyRule]]` into `dict[str, RuleSpec]`)
- Modify: `src/zabbix_automap/pipeline.py:106-118` (drop `_PARAMS_FOR`)
- Modify: `src/zabbix_automap/pipeline.py:314-323` (rewrite `_make_rule_entry` to read from `RuleSpec`)
- Modify: `src/zabbix_automap/pipeline.py:84-101` (drop now-unused params imports)
- Test: `tests/unit/topology/test_rules_registry.py` (CREATE)

- [ ] **Step 1: Write the failing test**

`tests/unit/topology/test_rules_registry.py`:

```python
"""RuleSpec registry — every entry produces a rule class and a params class."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from zabbix_automap.topology.rules import RULES, RuleSpec
from zabbix_automap.topology.rules.base import TopologyRule


class TestRuleSpec:
    def test_rulespec_is_frozen_dataclass(self) -> None:
        from dataclasses import FrozenInstanceError, fields, is_dataclass

        spec = RULES["initial_placement"]
        assert is_dataclass(spec)
        with pytest.raises(FrozenInstanceError):
            type(spec).__setattr__(spec, "rule_cls", object)
        names = {f.name for f in fields(spec)}
        assert names == {"rule_cls", "params_cls"}

    def test_every_rule_resolves_to_rule_and_params(self) -> None:
        assert set(RULES.keys()) == {
            "initial_placement",
            "hypervisor.subnet_subblocks",
            "router.inner_placement",
            "internet.clouds",
            "internet.peer_links",
            "router.outer_connectivity",
            "localnet.placement",
            "router.subnet_references",
        }
        for name, spec in RULES.items():
            assert isinstance(spec, RuleSpec), name
            assert isinstance(spec.rule_cls, type), name
            instance = spec.rule_cls()
            assert isinstance(instance, TopologyRule), name
            assert issubclass(spec.params_cls, BaseModel), name
            spec.params_cls.model_validate({})  # default-constructible

    def test_unknown_key_returns_none(self) -> None:
        assert RULES.get("not.a.rule") is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/unit/topology/test_rules_registry.py -v`
Expected: FAIL with `ImportError: cannot import name 'RuleSpec' from 'zabbix_automap.topology.rules'`

- [ ] **Step 3: Implement `RuleSpec` in the registry**

Replace the entire body of `src/zabbix_automap/topology/rules/__init__.py` with:

```python
"""Topology rules registry.

Each entry maps a stable rule name to a :class:`RuleSpec` carrying both the
rule class and the pydantic params model. Adding a new rule = one new file
plus one new entry here. The pipeline reads both classes from a single
lookup so the params dispatch is no longer duplicated in
``Pipeline._make_rule_entry``.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel

from zabbix_automap.topology.rules.base import TopologyRule
from zabbix_automap.topology.rules.hypervisor_subnet_subblocks import (
    HypervisorSubnetSubblocksParams,
    HypervisorSubnetSubblocksRule,
)
from zabbix_automap.topology.rules.initial_placement import (
    InitialPlacementParams,
    InitialPlacementRule,
)
from zabbix_automap.topology.rules.internet_clouds import (
    InternetCloudsParams,
    InternetCloudsRule,
)
from zabbix_automap.topology.rules.internet_peer_links import (
    InternetPeerLinksParams,
    InternetPeerLinksRule,
)
from zabbix_automap.topology.rules.localnet_placement import (
    LocalnetPlacementParams,
    LocalnetPlacementRule,
)
from zabbix_automap.topology.rules.router_inner_placement import (
    RouterInnerPlacementParams,
    RouterInnerPlacementRule,
)
from zabbix_automap.topology.rules.router_outer_connectivity import (
    RouterOuterConnectivityParams,
    RouterOuterConnectivityRule,
)
from zabbix_automap.topology.rules.router_subnet_references import (
    RouterSubnetReferencesParams,
    RouterSubnetReferencesRule,
)


@dataclass(frozen=True)
class RuleSpec:
    """A registered rule + its pydantic Params class."""

    rule_cls: type[TopologyRule]
    params_cls: type[BaseModel]


RULES: dict[str, RuleSpec] = {
    "initial_placement": RuleSpec(InitialPlacementRule, InitialPlacementParams),
    "hypervisor.subnet_subblocks": RuleSpec(
        HypervisorSubnetSubblocksRule, HypervisorSubnetSubblocksParams
    ),
    "router.inner_placement": RuleSpec(RouterInnerPlacementRule, RouterInnerPlacementParams),
    "internet.clouds": RuleSpec(InternetCloudsRule, InternetCloudsParams),
    "internet.peer_links": RuleSpec(InternetPeerLinksRule, InternetPeerLinksParams),
    "router.outer_connectivity": RuleSpec(
        RouterOuterConnectivityRule, RouterOuterConnectivityParams
    ),
    "localnet.placement": RuleSpec(LocalnetPlacementRule, LocalnetPlacementParams),
    "router.subnet_references": RuleSpec(
        RouterSubnetReferencesRule, RouterSubnetReferencesParams
    ),
}

__all__ = [
    "RULES",
    "RuleSpec",
    "HypervisorSubnetSubblocksParams",
    "HypervisorSubnetSubblocksRule",
    "InitialPlacementParams",
    "InitialPlacementRule",
    "InternetCloudsParams",
    "InternetCloudsRule",
    "InternetPeerLinksParams",
    "InternetPeerLinksRule",
    "LocalnetPlacementParams",
    "LocalnetPlacementRule",
    "RouterInnerPlacementParams",
    "RouterInnerPlacementRule",
    "RouterOuterConnectivityParams",
    "RouterOuterConnectivityRule",
    "RouterSubnetReferencesParams",
    "RouterSubnetReferencesRule",
    "TopologyRule",
]
```

- [ ] **Step 4: Run registry test, expect pass**

Run: `.venv/bin/pytest tests/unit/topology/test_rules_registry.py -v`
Expected: PASS — three tests green.

- [ ] **Step 5: Update `Pipeline._make_rule_entry` to read from `RuleSpec`**

In `src/zabbix_automap/pipeline.py` delete the `_PARAMS_FOR` block at lines 106-118 in its entirety. Also delete the now-unused params imports at lines 86-101 (`HypervisorSubnetSubblocksParams`, `InitialPlacementParams`, `InternetCloudsParams`, `InternetPeerLinksParams`, `LocalnetPlacementParams`, `RouterInnerPlacementParams`, `RouterOuterConnectivityParams`, `RouterSubnetReferencesParams`).

Add the import for `RuleSpec`:

```python
from zabbix_automap.topology.rules import RULES, RuleSpec
```

Replace `_make_rule_entry` (lines 314-323) with:

```python
    @staticmethod
    def _make_rule_entry(rule_cfg: TopologyRuleConfig) -> RuleEntry:
        spec = RULES.get(rule_cfg.rule)
        if spec is None:
            raise ValueError(f"Unknown topology rule: {rule_cfg.rule}")
        params = spec.params_cls.model_validate(rule_cfg.params)
        return RuleEntry(rule=spec.rule_cls(), params=params, enabled=rule_cfg.enabled)
```

(Phase D will extend this method to handle `rule_cfg.rule == "declarative"`. Do not add that branch yet.)

- [ ] **Step 6: Run regression suite**

Run: `.venv/bin/pytest tests/unit/topology/ tests/unit/test_pipeline.py -v`
Expected: PASS — registry tests + downstream pipeline tests still pass.

- [ ] **Step 7: Run full lint+test**

Run: `scripts/check.sh`
Expected: PASS — ruff, format, mypy, unit tests all green. The `RuleSpec` import in `pipeline.py` is used; the deleted params imports no longer trigger unused-import warnings.

- [ ] **Step 8: Commit**

```bash
git add src/zabbix_automap/topology/rules/__init__.py src/zabbix_automap/pipeline.py tests/unit/topology/test_rules_registry.py
git commit -m "$(cat <<'EOF'
refactor(topology): collapse rule registry into single RuleSpec map (T6/P3)

Drop _PARAMS_FOR duplication in pipeline. RULES now maps name -> RuleSpec(rule_cls, params_cls). _make_rule_entry reads both classes from one lookup.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task A.2 — `BuildReport` with rule failures

**Files:**
- Modify: `src/zabbix_automap/topology/engine.py:1-91` (add `RuleFailure` and `BuildReport`; `build()` returns `BuildReport`)
- Modify: `src/zabbix_automap/pipeline.py:420-433` (consume `report.tree`, append `rule_failures` to errors)
- Modify: `src/zabbix_automap/pipeline.py:392-418` (`_safe_render` collects rule failure strings)
- Test: `tests/unit/topology/test_engine.py` (extend with `BuildReport`/failure tests)

- [ ] **Step 1: Write the failing tests**

Append to `tests/unit/topology/test_engine.py`:

```python
class TestBuildReport:
    def test_build_returns_buildreport_with_tree_and_no_failures(self) -> None:
        from zabbix_automap.topology.engine import BuildReport, RuleFailure
        engine = TopologyEngine(rules=[])
        report = engine.build([])
        assert isinstance(report, BuildReport)
        assert report.tree.root.id == "root"
        assert report.rule_failures == []
        assert all(isinstance(f, RuleFailure) for f in report.rule_failures)

    def test_rule_failure_recorded_when_rule_raises(self) -> None:
        from pydantic import BaseModel

        from zabbix_automap.topology.context import TopologyContext
        from zabbix_automap.topology.engine import (
            BuildReport,
            RuleEntry,
            RuleFailure,
            TopologyEngine,
        )

        class _BoomParams(BaseModel):
            pass

        class _BoomRule:
            name = "boom"
            priority = 50
            description = "always raises"

            def applies_to(self, hosts: list) -> bool:
                return True

            def execute(self, ctx: TopologyContext, params: BaseModel) -> None:
                raise ValueError("boom kaboom")

        engine = TopologyEngine(rules=[RuleEntry(rule=_BoomRule(), params=_BoomParams())])
        report: BuildReport = engine.build([])
        assert len(report.rule_failures) == 1
        failure: RuleFailure = report.rule_failures[0]
        assert failure.rule_name == "boom"
        assert failure.error_type == "ValueError"
        assert "boom kaboom" in failure.message
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/topology/test_engine.py::TestBuildReport -v`
Expected: FAIL — `BuildReport`/`RuleFailure` do not exist.

- [ ] **Step 3: Implement `BuildReport` and `RuleFailure`; switch `build()` return type**

Rewrite `src/zabbix_automap/topology/engine.py` body so `build()` returns a `BuildReport` (the previous DocString from the file is preserved verbatim above the imports):

```python
"""TopologyEngine — runs the topology rule pipeline and finalises the tree.

The engine is the single entry point that turns a list of ``EnrichedHost``
objects into a fully-populated :class:`TopologyTree`. It runs every registered
``TopologyRule`` in priority order (lowest first), wraps each rule's
``execute`` call in ``ctx.rule(name)`` so node/link provenance is recorded
automatically, isolates per-rule failures so one broken rule does not kill the
whole build, and finally invokes :func:`finalize_links` to populate
``lca_node_id`` on every link.

Each ``build()`` call returns a :class:`BuildReport` carrying both the
finalised tree and a list of :class:`RuleFailure` records for any rule that
raised an expected exception. Callers (e.g. ``Pipeline``) surface those
failures up the stack so swallowed errors stay visible.

Replaces the orchestration of the legacy ``builder.graph.build_tree`` function.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from pydantic import BaseModel

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    NodeType,
    TopologyTree,
)
from zabbix_automap.topology.context import TopologyContext
from zabbix_automap.topology.lca import finalize_links, prune_empty_containers
from zabbix_automap.topology.rules.base import TopologyRule

logger = logging.getLogger(__name__)


@dataclass
class RuleEntry:
    """A registered rule + its bound parameters and on/off switch."""

    rule: TopologyRule
    params: BaseModel
    enabled: bool = True


@dataclass(frozen=True)
class RuleFailure:
    """One swallowed rule failure recorded by ``TopologyEngine.build``."""

    rule_name: str
    error_type: str
    message: str


@dataclass
class BuildReport:
    """Result of one ``TopologyEngine.build`` invocation.

    ``tree`` is the finalised tree (LCA filled, empty containers pruned).
    ``rule_failures`` carries one entry per rule whose ``execute`` raised an
    expected exception (``ValueError``/``KeyError``/``RuntimeError``).
    Programming bugs (``TypeError``, ``AssertionError``, etc.) still propagate.
    """

    tree: TopologyTree
    rule_failures: list[RuleFailure] = field(default_factory=list)


class TopologyEngine:
    """Pipeline orchestrator: runs registered rules and finalises the tree."""

    def __init__(self, rules: list[RuleEntry]) -> None:
        self._rules: list[RuleEntry] = sorted(rules, key=lambda r: r.rule.priority)

    def build(self, hosts: list[EnrichedHost]) -> BuildReport:
        """Run the full pipeline against ``hosts`` and return a ``BuildReport``."""
        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=hosts, tree=tree)
        failures: list[RuleFailure] = []

        for entry in self._rules:
            if not entry.enabled:
                continue
            if not entry.rule.applies_to(hosts):
                continue
            try:
                with ctx.rule(entry.rule.name):
                    entry.rule.execute(ctx, entry.params)
            except (ValueError, KeyError, RuntimeError) as exc:
                logger.error("rule %r failed: %s", entry.rule.name, exc, exc_info=True)
                failures.append(
                    RuleFailure(
                        rule_name=entry.rule.name,
                        error_type=type(exc).__name__,
                        message=str(exc),
                    )
                )

        finalize_links(tree)
        prune_empty_containers(tree)
        return BuildReport(tree=tree, rule_failures=failures)
```

- [ ] **Step 4: Update `Pipeline` consumers to unwrap `BuildReport`**

In `src/zabbix_automap/pipeline.py`:

Replace `_render_for_subset` (lines 420-433) with:

```python
    @staticmethod
    def _render_for_subset(
        hosts: list[EnrichedHost],
        *,
        engine: TopologyEngine,
        layout: AdaptiveLayoutAlgorithm,
        policy: RenderPolicy,
        renderer: MapRenderer,
        map_name: str,
    ) -> tuple[RenderedMap, list[str]]:
        report = engine.build(hosts)
        layout_result = layout.compute(report.tree, capabilities=renderer.capabilities())
        plan = policy.build_plan(layout_result, map_name=map_name)
        rendered = renderer.render(plan)
        rule_errors = [
            f"rule {f.rule_name}: {f.message}" for f in report.rule_failures
        ]
        return rendered, rule_errors
```

Replace `_safe_render` (lines 392-418) with:

```python
    def _safe_render(
        self,
        *,
        label: str,
        hosts: list[EnrichedHost],
        map_name: str,
        engine: TopologyEngine,
        layout: AdaptiveLayoutAlgorithm,
        policy: RenderPolicy,
        renderer: MapRenderer,
        rendered: list[RenderedMap],
        errors: list[str],
    ) -> None:
        try:
            mapped, rule_errors = self._render_for_subset(
                hosts,
                engine=engine,
                layout=layout,
                policy=policy,
                renderer=renderer,
                map_name=map_name,
            )
        except _RENDER_LOOP_EXCEPTIONS as exc:
            errors.append(f"{label}: {exc}")
            logger.error("rendering %s failed: %s", label, exc, exc_info=True)
            return
        rendered.append(mapped)
        for re in rule_errors:
            errors.append(f"{label}: {re}")
```

- [ ] **Step 5: Run target tests**

Run: `.venv/bin/pytest tests/unit/topology/test_engine.py tests/unit/test_pipeline.py -v`
Expected: PASS — `BuildReport` tests green; pipeline tests still pass; new `rule_failures` surfaced as `errors` entries.

- [ ] **Step 6: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add src/zabbix_automap/topology/engine.py src/zabbix_automap/pipeline.py tests/unit/topology/test_engine.py
git commit -m "$(cat <<'EOF'
refactor(topology): TopologyEngine.build returns BuildReport (T8)

Add RuleFailure/BuildReport. Pipeline consumes report.tree and surfaces rule failures as PipelineRunReport errors so swallowed exceptions stay visible.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task A.3 — `NodeMetadata.kind` and `extra` fields

**Files:**
- Modify: `src/zabbix_automap/contracts/topology.py:35-42` (add `kind`, `extra`)
- Modify: `tests/unit/contracts/test_topology.py` (extend with kind/extra defaults)

- [ ] **Step 1: Write the failing tests**

Append to `tests/unit/contracts/test_topology.py`:

```python
class TestNodeMetadataKindExtra:
    def test_kind_defaults_to_none(self) -> None:
        from zabbix_automap.contracts.topology import NodeMetadata

        meta = NodeMetadata()
        assert meta.kind is None
        assert meta.extra == {}

    def test_kind_and_extra_round_trip(self) -> None:
        from zabbix_automap.contracts.topology import NodeMetadata

        meta = NodeMetadata(kind="subnet_subblock", extra={"subnet": "10.0.0.0/24"})
        assert meta.kind == "subnet_subblock"
        assert meta.extra == {"subnet": "10.0.0.0/24"}

    def test_extra_is_string_only(self) -> None:
        from zabbix_automap.contracts.topology import NodeMetadata

        # The annotation is dict[str, str]; this constructs a fresh map.
        meta = NodeMetadata(extra={"a": "b", "c": "d"})
        for k, v in meta.extra.items():
            assert isinstance(k, str)
            assert isinstance(v, str)

    def test_equality_includes_kind_and_extra(self) -> None:
        from zabbix_automap.contracts.topology import NodeMetadata

        a = NodeMetadata(kind="x", extra={"k": "v"})
        b = NodeMetadata(kind="x", extra={"k": "v"})
        c = NodeMetadata(kind="y", extra={"k": "v"})
        assert a == b
        assert a != c
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/contracts/test_topology.py::TestNodeMetadataKindExtra -v`
Expected: FAIL — `NodeMetadata.__init__()` rejects `kind`/`extra`.

- [ ] **Step 3: Add fields to `NodeMetadata`**

Replace the body of `NodeMetadata` in `src/zabbix_automap/contracts/topology.py` (lines 35-42) with:

```python
@dataclass
class NodeMetadata:
    """Typed metadata. Replaces dict[str, object] from old models.HierarchyNode.

    ``kind`` is a rule-defined classifier (e.g. ``"subnet_subblock"``,
    ``"router_localnet"``) used by downstream rules to disambiguate
    structurally-similar nodes without parsing labels. ``extra`` is a
    string-only typed bag for rule-defined metadata (e.g. ``{"subnet":
    "10.0.0.0/24"}``).
    """

    host: EnrichedHost | None = None
    source_node_id: str | None = None
    applied_rules: list[str] = field(default_factory=list)
    kind: str | None = None
    extra: dict[str, str] = field(default_factory=dict)
```

- [ ] **Step 4: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/contracts/test_topology.py -v`
Expected: PASS — defaults, round-trip, equality, type-narrowing all green.

- [ ] **Step 5: Run full QA gate (mypy on consumers; nothing should break since fields default)**

Run: `scripts/check.sh`
Expected: PASS — every existing call-site of `NodeMetadata(...)` still type-checks because `kind` and `extra` default.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/contracts/topology.py tests/unit/contracts/test_topology.py
git commit -m "$(cat <<'EOF'
feat(contracts): add NodeMetadata.kind and extra (T1/T3)

kind is a rule-defined classifier; extra is a string-only typed bag for rule-defined metadata. Both default so existing callers remain unaffected.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task A.4 — Structured `LinkVisual`

**Files:**
- Modify: `src/zabbix_automap/contracts/render.py:18-22` (extend `LinkVisual` with `in_metric`, `out_metric`, `metric_template`)
- Modify: `src/zabbix_automap/config/render_policy.py:37-41` (add `metric_template` to `LinkVisualSpec`)
- Modify: `tests/unit/contracts/test_render.py` (assert structured fields)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/contracts/test_render.py`:

```python
class TestLinkVisualStructured:
    def test_default_metric_fields_are_none_and_template_empty(self) -> None:
        from zabbix_automap.contracts.render import LinkVisual

        visual = LinkVisual(label_text="hi", style="solid")
        assert visual.in_metric is None
        assert visual.out_metric is None
        assert visual.metric_template == ""

    def test_metric_template_set_explicitly(self) -> None:
        from zabbix_automap.contracts.render import LinkVisual
        from zabbix_automap.contracts.topology import ItemRef

        in_ref = ItemRef(item_id="1", technical_host="h1", key="net.if.in[eth0]")
        out_ref = ItemRef(item_id="2", technical_host="h1", key="net.if.out[eth0]")
        visual = LinkVisual(
            label_text="",
            style="solid",
            in_metric=in_ref,
            out_metric=out_ref,
            metric_template="${in}\n${out}",
        )
        assert visual.in_metric == in_ref
        assert visual.out_metric == out_ref
        assert visual.metric_template == "${in}\n${out}"

    def test_label_text_only_no_template(self) -> None:
        from zabbix_automap.contracts.render import LinkVisual

        visual = LinkVisual(label_text="literal label", style="dashed")
        assert visual.label_text == "literal label"
        assert visual.metric_template == ""
        assert visual.in_metric is None
        assert visual.out_metric is None

    def test_link_visual_is_frozen(self) -> None:
        from dataclasses import FrozenInstanceError

        from zabbix_automap.contracts.render import LinkVisual

        visual = LinkVisual(label_text="x", style="solid")
        try:
            type(visual).__setattr__(visual, "label_text", "y")
        except FrozenInstanceError:
            return
        raise AssertionError("LinkVisual must be frozen")
```

- [ ] **Step 2: Run test, expect fail**

Run: `.venv/bin/pytest tests/unit/contracts/test_render.py::TestLinkVisualStructured -v`
Expected: FAIL — `LinkVisual` rejects `in_metric`, `out_metric`, `metric_template`.

- [ ] **Step 3: Extend `LinkVisual` and `LinkVisualSpec`**

In `src/zabbix_automap/contracts/render.py`, update imports and the `LinkVisual` block. Replace lines 1-22 with:

```python
"""Render contracts. Plan from RenderPolicy → executor by MapRenderer."""

from __future__ import annotations

from dataclasses import dataclass, field

from zabbix_automap.contracts.layout import Geometry, LayoutResult
from zabbix_automap.contracts.topology import ItemRef


@dataclass(frozen=True)
class ElementVisual:
    icon_id: str
    label_text: str
    background_color: str | None = None
    border_color: str | None = None


@dataclass(frozen=True)
class LinkVisual:
    """Backend-agnostic link rendering instructions.

    ``label_text`` is the literal label rendered when ``metric_template`` is
    empty. ``metric_template`` is a ``string.Template`` string with
    ``${in}``/``${out}`` placeholders the renderer materialises with backend
    syntax (Zabbix ``{?last(...)}``, Prometheus ``rate(...)`` etc). When
    both are set, ``metric_template`` wins — the design assumes mutually
    exclusive use.
    """

    label_text: str
    style: str  # "solid" | "dashed"
    in_metric: ItemRef | None = None
    out_metric: ItemRef | None = None
    metric_template: str = ""
```

In `src/zabbix_automap/config/render_policy.py`, replace the `LinkVisualSpec` block (lines 37-41) with:

```python
class LinkVisualSpec(BaseModel):
    """Visual rule for a TopologyLink that matches the rule's matcher."""

    label_template: str = ""
    style: str = "solid"  # "solid" | "dashed"
    metric_template: str = ""  # ${in}/${out} placeholders; renderer substitutes
```

- [ ] **Step 4: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/contracts/test_render.py tests/unit/config/ -v`
Expected: PASS.

- [ ] **Step 5: Run full check**

Run: `scripts/check.sh`
Expected: PASS — existing renderer/policy tests still pass because both new fields default.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/contracts/render.py src/zabbix_automap/config/render_policy.py tests/unit/contracts/test_render.py
git commit -m "$(cat <<'EOF'
feat(contracts): structured LinkVisual + metric_template (R1)

Add in_metric, out_metric, metric_template to LinkVisual. Add metric_template to LinkVisualSpec. Both default; consumers (RenderPolicy, ZabbixSysmapRenderer) updated in Phase F.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task A.5 — Phase A regression sweep

**Files:**
- (no source changes — pure regression run)

- [ ] **Step 1: Run full QA gate**

Run: `scripts/qa.sh`
Expected: PASS — ruff, format, mypy, pylint, bandit, vulture, deptry, pip-audit, pytest with coverage ≥90%.

- [ ] **Step 2: If any gate fails, fix in place (no suppressions)**

For each failure:
- ruff/format: run `scripts/fix.sh`, re-stage, retry.
- mypy: address the type error directly (no `# type: ignore`).
- pylint: refactor or update the relevant `pyproject.toml` rule globally.
- coverage: add a focused test exercising the missing branch.

- [ ] **Step 3: Commit any fixes**

```bash
git add -p
git commit -m "$(cat <<'EOF'
chore(qa): tidy Phase A regressions to keep qa.sh green

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

(If no fixes were needed, skip the commit.)

**Phase A done when:**
- [ ] T6/P3 (single rule registry) — A1 closed.
- [ ] T8 (BuildReport) — A2 closed.
- [ ] T1/T3 (kind+extra on NodeMetadata) — A3 closed; consumers in B will populate.
- [ ] R1 (structured LinkVisual) — A4 closed; consumers in F will populate.
- [ ] `scripts/qa.sh` exits 0.

---

## Phase B — Topology rules adopt new contracts

**Orientation.** Phase B consumes A3 (`kind`+`extra`) and adds three behaviours that depend on it. B1 routes through `ensure_container` so every container creation is URL-encoded and can carry a `kind` (the API every other Phase B task depends on). B2 stamps `kind` (and `extra` where applicable) on every container/cloud the eight rules create — this is the data the disambiguation rewrites read. B3–B5 rewrite three label/heuristic-based detections (`_is_inner_router`, `_subnet_of_container`, ancestor filter for outer routers) to use `kind`/`extra` directly. B6 extends the per-rule unit tests so the new behaviours are pinned.

### Task B.1 — `ensure_container` URL-encodes label, accepts `kind`

**Files:**
- Modify: `src/zabbix_automap/topology/context.py:99-118` (rewrite `ensure_container`)
- Modify: `tests/unit/topology/test_context.py` (extend with URL-encoding + kind tests)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/topology/test_context.py`:

```python
class TestEnsureContainerEncoding:
    def test_label_with_slash_is_url_encoded_in_id(self) -> None:
        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeType,
            TopologyTree,
        )
        from zabbix_automap.topology.context import TopologyContext

        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("test"):
            container = ctx.ensure_container("root", "10.0.0.0/24")
        assert container.label == "10.0.0.0/24"  # display preserved
        assert container.id == "root/10.0.0.0%2F24"  # `/` is %2F

    def test_label_with_special_characters_is_url_encoded(self) -> None:
        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeType,
            TopologyTree,
        )
        from zabbix_automap.topology.context import TopologyContext

        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("test"):
            container = ctx.ensure_container("root", "Site A/B")
        assert container.label == "Site A/B"
        assert container.id == "root/Site%20A%2FB"

    def test_kind_is_stored_on_metadata(self) -> None:
        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeType,
            TopologyTree,
        )
        from zabbix_automap.topology.context import TopologyContext

        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("subblocks"):
            container = ctx.ensure_container("root", "10.0.0.0/24", kind="subnet_subblock")
        assert container.metadata.kind == "subnet_subblock"
        assert container.metadata.applied_rules == ["subblocks"]

    def test_existing_container_returned_without_changing_kind(self) -> None:
        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeType,
            TopologyTree,
        )
        from zabbix_automap.topology.context import TopologyContext

        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("first"):
            first = ctx.ensure_container("root", "Moscow", kind="city")
        with ctx.rule("second"):
            second = ctx.ensure_container("root", "Moscow", kind="DIFFERENT")
        assert first is second
        assert second.metadata.kind == "city"
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/topology/test_context.py::TestEnsureContainerEncoding -v`
Expected: FAIL — `ensure_container` does not accept `kind=`; container id is `root/10.0.0.0/24` (raw, contains literal slashes).

- [ ] **Step 3: Implement URL-encoding + `kind` on `ensure_container`**

Replace lines 99-118 of `src/zabbix_automap/topology/context.py` with:

```python
    def ensure_container(
        self,
        parent_id: str,
        label: str,
        *,
        kind: str | None = None,
    ) -> HierarchyNode:
        """Return the existing container with ``label`` under ``parent_id`` or create one.

        ``label`` is preserved verbatim for display. The id segment is
        URL-encoded so labels containing ``/``, spaces, or other reserved
        characters never collide with the path-style id grammar
        (``"<parent_id>/<segment>"``).

        ``kind`` is the rule-defined classifier stored on the new node's
        ``NodeMetadata.kind`` so downstream rules can disambiguate
        structurally-similar containers without parsing labels. When the
        container already exists, ``kind`` is ignored — the first creator
        wins.
        """
        import urllib.parse

        parent = self._node_index[parent_id]
        for child in parent.children:
            if child.node_type == NodeType.CONTAINER and child.label == label:
                return child
        safe_segment = urllib.parse.quote(label, safe="")
        node = HierarchyNode(
            id=f"{parent.id}/{safe_segment}",
            label=label,
            node_type=NodeType.CONTAINER,
            metadata=NodeMetadata(
                applied_rules=[self._active_rule] if self._active_rule else [],
                kind=kind,
            ),
        )
        parent.children.append(node)
        self._node_index[node.id] = node
        return node
```

(Keep the `import urllib.parse` at module top once Python ruff complains about local imports — the conventional fix is to move it to the import block; ruff's `E402` should not trigger here because the import is local-scoped, but if the QA gate flags it, hoist `import urllib.parse` to the top of `context.py` next to the existing imports.)

- [ ] **Step 4: Hoist the `urllib.parse` import**

Top of `src/zabbix_automap/topology/context.py`, immediately after `from contextlib import contextmanager`, add:

```python
import urllib.parse
```

And remove the local `import urllib.parse` from inside `ensure_container`.

- [ ] **Step 5: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/topology/test_context.py -v`
Expected: PASS — encoding + kind round-trip + `first creator wins` all green.

- [ ] **Step 6: Run regression suite (every rule that calls `ensure_container`)**

Run: `.venv/bin/pytest tests/unit/topology/ -v`
Expected: PASS — note: any test that asserts `container.id` contains a literal `/` from the label needs updating to `%2F`. If a test fails on a hardcoded id, update the expected id string.

- [ ] **Step 7: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add src/zabbix_automap/topology/context.py tests/unit/topology/test_context.py
git commit -m "$(cat <<'EOF'
feat(topology): URL-encode container id + accept kind in ensure_container (T2/T1)

Container ids built from labels with /, spaces, etc. are now URL-encoded so the path-style id grammar stays unambiguous. ensure_container also accepts kind= to stamp NodeMetadata.kind for downstream disambiguation.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task B.2 — Rules emit `kind` (and `extra` where relevant)

**Files:**
- Modify: `src/zabbix_automap/topology/rules/initial_placement.py:81-106` (pass `kind=field_name`)
- Modify: `src/zabbix_automap/topology/rules/hypervisor_subnet_subblocks.py:34-59` (pass `kind="subnet_subblock"`, set `extra["subnet"]=subnet`)
- Modify: `src/zabbix_automap/topology/rules/internet_clouds.py:69-103` (set `kind="internet_cloud"` on cloud)
- Modify: `src/zabbix_automap/topology/rules/router_outer_connectivity.py:64-111` (set `kind="router_localnet"`, `extra["subnet"]=subnet`)
- Modify: `src/zabbix_automap/topology/rules/localnet_placement.py:52-101` (set `kind="subnet_localnet"`, `extra["subnet"]=subnet`)

- [ ] **Step 1: Write the failing tests**

Append to `tests/unit/topology/rules/test_initial_placement.py`:

```python
class TestKindStamping:
    def test_initial_placement_stamps_kind_per_grouping_field(self) -> None:
        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeType,
            TopologyTree,
        )
        from zabbix_automap.topology.context import TopologyContext
        from zabbix_automap.topology.rules.initial_placement import (
            InitialPlacementParams,
            InitialPlacementRule,
        )
        # Re-use whatever EnrichedHost factory exists in this test module.
        host = _make_host(
            display_name="h1",
            location="EU",
            city="Moscow",
            role="vm",
        )
        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[host], tree=tree)
        rule = InitialPlacementRule()
        params = InitialPlacementParams(grouping_field_path=["location", "city", "role"])
        with ctx.rule(rule.name):
            rule.execute(ctx, params)
        eu = ctx.get_node("root/EU")
        assert eu is not None and eu.metadata.kind == "location"
        moscow = ctx.get_node("root/EU/Moscow")
        assert moscow is not None and moscow.metadata.kind == "city"
        vm_role = ctx.get_node("root/EU/Moscow/vm")
        assert vm_role is not None and vm_role.metadata.kind == "role"
```

Append to `tests/unit/topology/rules/test_hypervisor_subnet_subblocks.py`:

```python
class TestSubnetSubblockKind:
    def test_subnet_container_is_marked_subnet_subblock_with_subnet_extra(self) -> None:
        # Re-use existing helpers in the file to spin up a tree with a hypervisor
        # container and one VM inside it. After running the rule the rule must
        # have created a sub-container with kind=subnet_subblock and
        # extra["subnet"]=<cidr>.
        ctx = _build_ctx_with_one_vm("10.0.0.0/24")
        from zabbix_automap.topology.rules.hypervisor_subnet_subblocks import (
            HypervisorSubnetSubblocksParams,
            HypervisorSubnetSubblocksRule,
        )
        rule = HypervisorSubnetSubblocksRule()
        with ctx.rule(rule.name):
            rule.execute(ctx, HypervisorSubnetSubblocksParams())
        subblock = next(
            n for n in ctx.find_nodes() if n.metadata.kind == "subnet_subblock"
        )
        assert subblock.metadata.extra.get("subnet") == "10.0.0.0/24"
```

(If `_build_ctx_with_one_vm` is not already in the test module, add a small fixture above the test class — copy the pattern from existing tests in the same file.)

Append similar `kind`-assertion stanzas to `tests/unit/topology/rules/test_internet_clouds.py`, `tests/unit/topology/rules/test_router_outer_connectivity.py`, `tests/unit/topology/rules/test_localnet_placement.py`. Each asserts the freshly-created cloud carries the documented `kind`:

```python
class TestKindOnCloud:
    def test_internet_cloud_kind(self) -> None:
        # Build minimal ctx with one router host; run InternetCloudsRule.
        # Assert the new INTERNET node has metadata.kind == "internet_cloud".
        ctx = _build_router_ctx()
        from zabbix_automap.topology.rules.internet_clouds import (
            InternetCloudsParams,
            InternetCloudsRule,
        )
        rule = InternetCloudsRule()
        with ctx.rule(rule.name):
            rule.execute(ctx, InternetCloudsParams())
        cloud = next(n for n in ctx.find_nodes() if n.metadata.kind == "internet_cloud")
        assert cloud.node_type.value == "internet"
```

(For the outer/localnet rule tests, the `kind` to assert is `"router_localnet"` and `"subnet_localnet"` respectively, with `extra["subnet"]` populated.)

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/topology/rules/ -v -k "Kind"`
Expected: FAIL — rules do not yet stamp `kind`.

- [ ] **Step 3: Stamp `kind` in `initial_placement`**

In `src/zabbix_automap/topology/rules/initial_placement.py` replace the `for field_name in cfg.grouping_field_path:` block inside `execute` (lines 89-96) with:

```python
            for field_name in cfg.grouping_field_path:
                value = _level_value(host, field_name)
                if value is None:
                    if field_name in fallback_skip:
                        continue
                    value = cfg.fallback_label
                container = ctx.ensure_container(container_id, value, kind=field_name)
                container_id = container.id
```

- [ ] **Step 4: Stamp `kind` and `extra` in `hypervisor_subnet_subblocks`**

In `src/zabbix_automap/topology/rules/hypervisor_subnet_subblocks.py`, replace the tail of `execute` (lines 47-59) with:

```python
            subnet = networks[0]
            vm_node_id = f"host:{host.raw.host_id}"
            vm_node = ctx.get_node(vm_node_id)
            if vm_node is None:
                continue

            parent = ctx.parent_of(vm_node_id)
            if parent is None:
                continue

            subnet_container = ctx.ensure_container(
                parent.id, subnet, kind="subnet_subblock"
            )
            subnet_container.metadata.extra["subnet"] = subnet
            ctx.move_node(vm_node_id, subnet_container.id)
```

(The `extra` dict is mutable and `ensure_container` returns the container regardless of whether it was just created or pre-existing — assigning `extra["subnet"]` is idempotent.)

- [ ] **Step 5: Stamp `kind` in `internet_clouds`**

In `src/zabbix_automap/topology/rules/internet_clouds.py`, replace the cloud-creation block in `execute` (lines 89-96) with:

```python
            cloud_id = f"internet:{host.raw.host_id}"
            cloud = HierarchyNode(
                id=cloud_id,
                label="Internet",
                node_type=NodeType.INTERNET,
                metadata=NodeMetadata(kind="internet_cloud"),
            )
            ctx.add_node(cloud, parent.id)
```

- [ ] **Step 6: Stamp `kind` and `extra` in `router_outer_connectivity` and `localnet_placement`**

In `src/zabbix_automap/topology/rules/router_outer_connectivity.py`, replace the cloud-creation block (lines 98-106) with:

```python
                cloud_id = f"localnet:{router.raw.host_id}:{subnet}"
                if ctx.get_node(cloud_id) is None:
                    cloud = HierarchyNode(
                        id=cloud_id,
                        label=f"localnet\n{subnet}",
                        node_type=NodeType.LOCALNET,
                        metadata=NodeMetadata(
                            kind="router_localnet",
                            extra={"subnet": subnet},
                        ),
                    )
                    ctx.add_node(cloud, parent.id)
```

In `src/zabbix_automap/topology/rules/localnet_placement.py`, replace the cloud-creation block (lines 81-88) with:

```python
            cloud_id = f"localnet:{container.id}"
            cloud = HierarchyNode(
                id=cloud_id,
                label=f"localnet\n{subnet}",
                node_type=NodeType.LOCALNET,
                metadata=NodeMetadata(
                    kind="subnet_localnet",
                    extra={"subnet": subnet},
                ),
            )
            ctx.add_node(cloud, container.id)
```

- [ ] **Step 7: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/topology/rules/ -v`
Expected: PASS — kind/extra stamps verified for all five touched rules.

- [ ] **Step 8: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 9: Commit**

```bash
git add src/zabbix_automap/topology/rules/initial_placement.py src/zabbix_automap/topology/rules/hypervisor_subnet_subblocks.py src/zabbix_automap/topology/rules/internet_clouds.py src/zabbix_automap/topology/rules/router_outer_connectivity.py src/zabbix_automap/topology/rules/localnet_placement.py tests/unit/topology/rules/
git commit -m "$(cat <<'EOF'
feat(topology): rules stamp NodeMetadata.kind and subnet extra (T1/T3)

initial_placement marks each grouping container with kind=field_name. Subnet sub-blocks, internet clouds, router/subnet localnet clouds carry the documented kind plus extra['subnet'] where applicable. Phase B3-B5 will rewrite three label-parsing detections to read these.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task B.3 — `_is_inner_router` reads `kind` instead of `'/'`

**Files:**
- Modify: `src/zabbix_automap/topology/rules/router_outer_connectivity.py:40-47` (rewrite `_is_inner_router`)
- Modify: `tests/unit/topology/rules/test_router_outer_connectivity.py` (add false-positive test)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/topology/rules/test_router_outer_connectivity.py`:

```python
class TestInnerRouterDetection:
    def test_label_with_slash_does_not_false_positive(self) -> None:
        """A container labelled 'HA/Pair' must NOT be treated as a subnet sub-block."""
        # Build: root -> HA/Pair (kind=None, NOT subnet_subblock) -> router host
        from zabbix_automap.contracts import (
            EnrichedHost,
            HierarchyNode,
            NodeMetadata,
            NodeType,
            ResolvedField,
            TopologyTree,
        )
        from zabbix_automap.contracts.facts import RawHostFacts
        from zabbix_automap.topology.context import TopologyContext
        from zabbix_automap.topology.rules.router_outer_connectivity import (
            _is_inner_router,
        )

        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("test"):
            ha_pair = ctx.ensure_container("root", "HA/Pair", kind=None)
        router = HierarchyNode(
            id="host:1",
            label="r1",
            node_type=NodeType.GATEWAY,
            metadata=NodeMetadata(),
        )
        ctx.add_node(router, ha_pair.id)
        assert _is_inner_router(ctx, "host:1") is False

    def test_subnet_subblock_ancestor_marks_inner(self) -> None:
        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeMetadata,
            NodeType,
            TopologyTree,
        )
        from zabbix_automap.topology.context import TopologyContext
        from zabbix_automap.topology.rules.router_outer_connectivity import (
            _is_inner_router,
        )

        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("test"):
            block = ctx.ensure_container("root", "10.0.0.0/24", kind="subnet_subblock")
        router = HierarchyNode(
            id="host:1",
            label="r1",
            node_type=NodeType.GATEWAY,
            metadata=NodeMetadata(),
        )
        ctx.add_node(router, block.id)
        assert _is_inner_router(ctx, "host:1") is True
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/topology/rules/test_router_outer_connectivity.py::TestInnerRouterDetection -v`
Expected: FAIL — `_is_inner_router` currently returns True for any ancestor label containing `/`, including `HA/Pair`.

- [ ] **Step 3: Rewrite `_is_inner_router`**

In `src/zabbix_automap/topology/rules/router_outer_connectivity.py`, replace lines 40-47 with:

```python
def _is_inner_router(ctx: TopologyContext, router_node_id: str) -> bool:
    """A router is 'inner' iff some ancestor container has kind='subnet_subblock'."""
    parent = ctx.parent_of(router_node_id)
    while parent is not None and parent.id != "root":
        if parent.metadata.kind == "subnet_subblock":
            return True
        parent = ctx.parent_of(parent.id)
    return False
```

- [ ] **Step 4: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/topology/rules/test_router_outer_connectivity.py -v`
Expected: PASS — `HA/Pair` no longer false-positives, `subnet_subblock` still flags inner.

- [ ] **Step 5: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/topology/rules/router_outer_connectivity.py tests/unit/topology/rules/test_router_outer_connectivity.py
git commit -m "$(cat <<'EOF'
fix(topology): inner-router detection via kind, not '/' in label (T1)

Detect inner routers by walking ancestors looking for kind='subnet_subblock' instead of substring-matching '/'. Containers labelled 'HA/Pair' no longer false-positive.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task B.4 — `_subnet_of_container` reads `metadata.extra`

**Files:**
- Modify: `src/zabbix_automap/topology/rules/router_subnet_references.py:94-105` (rewrite `_subnet_of_container`)
- Modify: `src/zabbix_automap/topology/rules/router_subnet_references.py:53-92` (drop `vm_role` plumbing in caller)
- Modify: `tests/unit/topology/rules/test_router_subnet_references.py` (extend with extras-driven test)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/topology/rules/test_router_subnet_references.py`:

```python
class TestSubnetFromExtras:
    def test_subnet_read_from_metadata_extra(self) -> None:
        """The rule must read subnet from container.metadata.extra['subnet']
        even when no VM child exists yet (e.g. references rule sees the
        container after subnet_subblocks but before VMs are inspected here)."""
        # Build: root -> hypervisor container (kind=None) -> subnet block
        # (kind=subnet_subblock, extra=subnet=10.0.0.0/24) with NO VM children.
        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeMetadata,
            NodeType,
            TopologyTree,
        )
        from zabbix_automap.topology.context import TopologyContext
        from zabbix_automap.topology.rules.router_subnet_references import (
            RouterSubnetReferencesRule,
        )

        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("setup"):
            block = ctx.ensure_container("root", "10.0.0.0/24", kind="subnet_subblock")
            block.metadata.extra["subnet"] = "10.0.0.0/24"

        rule = RouterSubnetReferencesRule()
        # We test the helper directly:
        assert rule._subnet_of_container(block) == "10.0.0.0/24"

    def test_returns_none_when_kind_not_subnet_subblock(self) -> None:
        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeMetadata,
            NodeType,
        )
        from zabbix_automap.topology.rules.router_subnet_references import (
            RouterSubnetReferencesRule,
        )

        block = HierarchyNode(
            id="x",
            label="Random",
            node_type=NodeType.CONTAINER,
            metadata=NodeMetadata(kind="city", extra={"subnet": "10.0.0.0/24"}),
        )
        rule = RouterSubnetReferencesRule()
        assert rule._subnet_of_container(block) is None
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/topology/rules/test_router_subnet_references.py::TestSubnetFromExtras -v`
Expected: FAIL — current `_subnet_of_container` walks children for VMs, returns None for the empty block.

- [ ] **Step 3: Rewrite `_subnet_of_container` to read from `metadata.extra`**

In `src/zabbix_automap/topology/rules/router_subnet_references.py`, replace lines 94-105 with:

```python
    def _subnet_of_container(self, container: HierarchyNode) -> str | None:
        """Return the subnet served by ``container`` based on metadata.extra.

        Reads the subnet from ``container.metadata.extra["subnet"]`` (set by
        ``hypervisor.subnet_subblocks``). Returns None when the container is
        not a subnet sub-block.
        """
        if container.metadata.kind != "subnet_subblock":
            return None
        return container.metadata.extra.get("subnet")
```

Update the caller in `execute` (lines 56-62 in the rewritten file) — drop the `cfg.vm_role` argument from the call:

```python
        for container in ctx.find_nodes(node_type=NodeType.CONTAINER):
            cloud_id = f"localnet:{container.id}"
            if ctx.get_node(cloud_id) is None:
                continue

            subnet = self._subnet_of_container(container)
            if subnet is None:
                continue
```

- [ ] **Step 4: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/topology/rules/test_router_subnet_references.py -v`
Expected: PASS — extras-based read works; non-subnet kinds return None.

- [ ] **Step 5: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/topology/rules/router_subnet_references.py tests/unit/topology/rules/test_router_subnet_references.py
git commit -m "$(cat <<'EOF'
fix(topology): _subnet_of_container reads metadata.extra (T5)

Drop the 'first VM child's first network' heuristic. Subnet now comes from container.metadata.extra['subnet'], populated by hypervisor.subnet_subblocks.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task B.5 — `router.outer_connectivity` filters by common ancestor

**Files:**
- Modify: `src/zabbix_automap/topology/rules/router_outer_connectivity.py` (add `_ancestors_with_kind`/`_shares_ancestor`; filter `find_nodes`)
- Modify: `src/zabbix_automap/topology/rules/router_outer_connectivity.py` (add `tenant_ancestor_kind` to params)
- Modify: `tests/unit/topology/rules/test_router_outer_connectivity.py` (add overlapping-CIDR test)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/topology/rules/test_router_outer_connectivity.py`:

```python
class TestOuterConnectivityAncestorFilter:
    def test_overlapping_cidr_two_cities_router_links_only_to_own_city(self) -> None:
        """Two cities each contain a hypervisor block with the same CIDR. A
        router living in city A must link only to city A's hypervisor block."""
        from zabbix_automap.contracts import (
            EnrichedHost,
            HierarchyNode,
            NodeMetadata,
            NodeType,
            ResolvedField,
            TopologyTree,
        )
        from zabbix_automap.contracts.facts import RawHostFacts
        from zabbix_automap.topology.context import TopologyContext
        from zabbix_automap.topology.rules.router_outer_connectivity import (
            RouterOuterConnectivityParams,
            RouterOuterConnectivityRule,
        )

        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("setup"):
            city_a = ctx.ensure_container("root", "CityA", kind="city")
            city_b = ctx.ensure_container("root", "CityB", kind="city")
            hyp_a = ctx.ensure_container(city_a.id, "10.0.0.0/24", kind="subnet_subblock")
            hyp_a.metadata.extra["subnet"] = "10.0.0.0/24"
            hyp_b = ctx.ensure_container(city_b.id, "10.0.0.0/24", kind="subnet_subblock")
            hyp_b.metadata.extra["subnet"] = "10.0.0.0/24"

        # Router host node placed under city A.
        router_host = _build_router_host(
            host_id="r1",
            networks=["10.0.0.0/24"],
        )
        ctx.hosts.append(router_host)
        router_node = HierarchyNode(
            id="host:r1",
            label="r1",
            node_type=NodeType.GATEWAY,
            metadata=NodeMetadata(host=router_host),
        )
        ctx.add_node(router_node, city_a.id)

        rule = RouterOuterConnectivityRule()
        with ctx.rule(rule.name):
            rule.execute(ctx, RouterOuterConnectivityParams())

        # Exactly one link, ending at hyp_a (city A's hypervisor block).
        links_from_router = [
            link for link in tree.links if link.source_id == "host:r1"
        ]
        assert len(links_from_router) == 1
        assert links_from_router[0].target_id == hyp_a.id
```

(If `_build_router_host` is not yet present in this test module, add a helper above the class that builds an `EnrichedHost` with a `role="router"` `ResolvedField` and `networks=ResolvedField(value=...)`. Copy the pattern from existing tests in the same file.)

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/topology/rules/test_router_outer_connectivity.py::TestOuterConnectivityAncestorFilter -v`
Expected: FAIL — without ancestor filtering, the router links to both `hyp_a` and `hyp_b`.

- [ ] **Step 3: Add `tenant_ancestor_kind` and ancestor helpers**

In `src/zabbix_automap/topology/rules/router_outer_connectivity.py`, replace the `RouterOuterConnectivityParams` block with:

```python
class RouterOuterConnectivityParams(BaseModel):
    """YAML-configurable knobs for the router.outer_connectivity rule."""

    gateway_role: str = "router"
    tenant_ancestor_kind: str = "city"
```

Add helpers immediately after `_is_inner_router`:

```python
def _ancestors_with_kind(
    ctx: TopologyContext, node_id: str, ancestor_kind: str
) -> set[str]:
    """Return ids of ancestors of ``node_id`` whose kind matches ``ancestor_kind``."""
    found: set[str] = set()
    parent = ctx.parent_of(node_id)
    while parent is not None and parent.id != "root":
        if parent.metadata.kind == ancestor_kind:
            found.add(parent.id)
        parent = ctx.parent_of(parent.id)
    return found


def _shares_ancestor(
    ctx: TopologyContext,
    node_id_a: str,
    node_id_b: str,
    ancestor_kind: str,
) -> bool:
    """True iff ``a`` and ``b`` share at least one ancestor with the given kind.

    When neither node has any ancestor with that kind (e.g. single-tenant
    deployment with no city-level grouping), returns True so the legacy
    behaviour is preserved.
    """
    a_ancestors = _ancestors_with_kind(ctx, node_id_a, ancestor_kind)
    b_ancestors = _ancestors_with_kind(ctx, node_id_b, ancestor_kind)
    if not a_ancestors and not b_ancestors:
        return True
    return bool(a_ancestors & b_ancestors)
```

- [ ] **Step 4: Filter `hyp_containers` by shared ancestor**

In the same file, replace the `hyp_containers = ctx.find_nodes(...)` block (lines 82-93) with:

```python
                hyp_containers = ctx.find_nodes(
                    node_type=NodeType.CONTAINER,
                    predicate=_matches_subnet,
                )
                hyp_containers = [
                    c
                    for c in hyp_containers
                    if _shares_ancestor(
                        ctx, router_node_id, c.id, cfg.tenant_ancestor_kind
                    )
                ]
                if hyp_containers:
                    for hyp in hyp_containers:
                        ctx.add_link(
                            source_id=router_node_id,
                            target_id=hyp.id,
                            label_placement=LabelPlacement.NONE,
                        )
                    continue
```

- [ ] **Step 5: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/topology/rules/test_router_outer_connectivity.py -v`
Expected: PASS — overlapping-CIDR scenario links only to own-city block; existing single-tenant scenarios (no city ancestors anywhere) still pass via the `not a_ancestors and not b_ancestors` short-circuit.

- [ ] **Step 6: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add src/zabbix_automap/topology/rules/router_outer_connectivity.py tests/unit/topology/rules/test_router_outer_connectivity.py
git commit -m "$(cat <<'EOF'
fix(topology): outer router connectivity filters by tenant ancestor (T4)

Add tenant_ancestor_kind (default 'city') to router.outer_connectivity. Routers only link to hypervisor sub-blocks sharing a configured ancestor kind. Single-tenant deployments (no such ancestor anywhere) keep the legacy unfiltered behaviour.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task B.6 — Phase B regression sweep

**Files:**
- (no source changes — pure regression run)

- [ ] **Step 1: Run full QA gate**

Run: `scripts/qa.sh`
Expected: PASS.

- [ ] **Step 2: Address any coverage gap on the new helpers**

If `_shares_ancestor`'s `not a_ancestors and not b_ancestors` branch is uncovered, add a single-tenant test to `tests/unit/topology/rules/test_router_outer_connectivity.py`:

```python
class TestSingleTenantFallback:
    def test_no_ancestor_kind_anywhere_does_not_filter(self) -> None:
        """When no node has the configured ancestor kind, filter passes through."""
        from zabbix_automap.topology.rules.router_outer_connectivity import (
            _shares_ancestor,
        )
        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeType,
            TopologyTree,
        )
        from zabbix_automap.topology.context import TopologyContext

        tree = TopologyTree(
            root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
        )
        ctx = TopologyContext(hosts=[], tree=tree)
        with ctx.rule("test"):
            a = ctx.ensure_container("root", "A", kind=None)
            b = ctx.ensure_container("root", "B", kind=None)
        assert _shares_ancestor(ctx, a.id, b.id, "city") is True
```

- [ ] **Step 3: Commit any coverage fixes**

```bash
git add tests/unit/topology/rules/test_router_outer_connectivity.py
git commit -m "$(cat <<'EOF'
test(topology): cover single-tenant fallback in _shares_ancestor

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

(Skip if no fix was needed.)

**Phase B done when:**
- [ ] T2 (URL-encode label in id) — B1 closed.
- [ ] T1/T3 (kind disambiguates clouds + inner-router detection) — B2/B3 closed.
- [ ] T5 (subnet from extras) — B4 closed.
- [ ] T4 (ancestor filter for outer router) — B5 closed.
- [ ] `scripts/qa.sh` exits 0.

---

## Phase C — Topology context perf

**Orientation.** Phase C is a pure-perf refactor inside `topology/context.py` and `topology/lca.py`. C1 maintains an inverse parent index so `parent_of()` is O(1); C2 caches the path-to-node walk so `finalize_links` runs in O(min(|p1|,|p2|)) per link instead of O(N) DFS. No behaviour changes, no contract changes. C3 pins the perf characteristics with focused tests.

### Task C.1 — Inverse parent index

**Files:**
- Modify: `src/zabbix_automap/topology/context.py:35-160` (maintain `_parent_of` dict; rewrite `_find_parent`/`parent_of`; update mutators)
- Modify: `tests/unit/topology/test_context_perf.py` (CREATE)

- [ ] **Step 1: Write the failing test**

`tests/unit/topology/test_context_perf.py`:

```python
"""Performance characteristics of TopologyContext mutations.

These tests do NOT measure wall-clock time; they assert that the context
maintains its inverse parent index correctly through every mutator
(``add_node``, ``move_node``, ``remove_node``, ``create_reference``,
``ensure_container``) — which is what gives ``parent_of`` its O(1)
characteristic.
"""

from __future__ import annotations

from zabbix_automap.contracts import (
    HierarchyNode,
    NodeMetadata,
    NodeType,
    TopologyTree,
)
from zabbix_automap.topology.context import TopologyContext


def _build_ctx() -> TopologyContext:
    tree = TopologyTree(
        root=HierarchyNode(id="root", label="Network", node_type=NodeType.CONTAINER)
    )
    return TopologyContext(hosts=[], tree=tree)


class TestInverseParentIndex:
    def test_root_has_no_parent(self) -> None:
        ctx = _build_ctx()
        assert ctx.parent_of("root") is None

    def test_add_node_records_parent(self) -> None:
        ctx = _build_ctx()
        node = HierarchyNode(
            id="x", label="x", node_type=NodeType.HOST, metadata=NodeMetadata()
        )
        ctx.add_node(node, "root")
        parent = ctx.parent_of("x")
        assert parent is not None and parent.id == "root"

    def test_ensure_container_records_parent(self) -> None:
        ctx = _build_ctx()
        with ctx.rule("test"):
            cnt = ctx.ensure_container("root", "City")
        parent = ctx.parent_of(cnt.id)
        assert parent is not None and parent.id == "root"

    def test_move_node_updates_parent(self) -> None:
        ctx = _build_ctx()
        with ctx.rule("test"):
            a = ctx.ensure_container("root", "A")
            b = ctx.ensure_container("root", "B")
        node = HierarchyNode(
            id="x", label="x", node_type=NodeType.HOST, metadata=NodeMetadata()
        )
        ctx.add_node(node, a.id)
        ctx.move_node("x", b.id)
        parent = ctx.parent_of("x")
        assert parent is not None and parent.id == b.id

    def test_remove_node_drops_parent_entry(self) -> None:
        ctx = _build_ctx()
        node = HierarchyNode(
            id="x", label="x", node_type=NodeType.HOST, metadata=NodeMetadata()
        )
        ctx.add_node(node, "root")
        ctx.remove_node("x")
        assert ctx.parent_of("x") is None

    def test_create_reference_records_parent(self) -> None:
        ctx = _build_ctx()
        src = HierarchyNode(
            id="src", label="src", node_type=NodeType.HOST, metadata=NodeMetadata()
        )
        ctx.add_node(src, "root")
        with ctx.rule("test"):
            cnt = ctx.ensure_container("root", "Block")
            ref = ctx.create_reference("src", cnt.id)
        parent = ctx.parent_of(ref.id)
        assert parent is not None and parent.id == cnt.id

    def test_parent_of_uses_dict_lookup_not_scan(self) -> None:
        """The inverse index is the only source of truth for parent_of."""
        ctx = _build_ctx()
        node = HierarchyNode(
            id="x", label="x", node_type=NodeType.HOST, metadata=NodeMetadata()
        )
        ctx.add_node(node, "root")
        # Corrupt the children list to prove parent_of does not scan them.
        ctx.tree.root.children.clear()
        parent = ctx.parent_of("x")
        assert parent is not None and parent.id == "root"
```

(The last test deliberately mutates `tree.root.children` to confirm `parent_of` reads from `_parent_of` rather than scanning. With the previous implementation that scans `children`, the test fails — `parent_of` would return None.)

- [ ] **Step 2: Run test, expect fail**

Run: `.venv/bin/pytest tests/unit/topology/test_context_perf.py -v`
Expected: FAIL — `test_parent_of_uses_dict_lookup_not_scan` returns None because the legacy implementation scans children.

- [ ] **Step 3: Add `_parent_of` dict and rewrite parent lookup**

In `src/zabbix_automap/topology/context.py`, update `__init__` (lines 35-40):

```python
    def __init__(self, hosts: list[EnrichedHost], tree: TopologyTree) -> None:
        self.hosts = hosts
        self.tree = tree
        self._active_rule: str = ""
        self._node_index: dict[str, HierarchyNode] = {}
        self._parent_of: dict[str, str | None] = {tree.root.id: None}
        self._index_node(tree.root, parent_id=None)
```

Replace `_index_node` (lines 42-45) with:

```python
    def _index_node(
        self, node: HierarchyNode, *, parent_id: str | None
    ) -> None:
        self._node_index[node.id] = node
        self._parent_of[node.id] = parent_id
        for child in node.children:
            self._index_node(child, parent_id=node.id)
```

Replace `_find_parent` and `parent_of` (lines 147-159) with:

```python
    def parent_of(self, node_id: str) -> HierarchyNode | None:
        """Return the parent of ``node_id`` or ``None`` for root / orphans / unknown ids.

        O(1) lookup via the inverse parent index maintained by every mutator.
        """
        parent_id = self._parent_of.get(node_id)
        if parent_id is None:
            return None
        return self._node_index.get(parent_id)
```

(The private `_find_parent` is removed; all its prior callers go through `parent_of` since they were already public-equivalent.)

- [ ] **Step 4: Maintain `_parent_of` in `ensure_container`**

In the `ensure_container` body (already updated by Task B.1), add `_parent_of` maintenance after `self._node_index[node.id] = node`:

```python
        parent.children.append(node)
        self._node_index[node.id] = node
        self._parent_of[node.id] = parent.id
        return node
```

- [ ] **Step 5: Maintain `_parent_of` in `add_node`**

Replace `add_node` (lines 120-131) with:

```python
    def add_node(self, node: HierarchyNode, parent_id: str) -> None:
        """Append ``node`` under ``parent_id`` and record the active rule."""
        if node.id in self._node_index:
            raise ValueError(
                f"Node id {node.id!r} already exists in the topology; "
                f"use move_node() to reparent or pick a unique id"
            )
        parent = self._node_index[parent_id]
        parent.children.append(node)
        if self._active_rule and self._active_rule not in node.metadata.applied_rules:
            node.metadata.applied_rules.append(self._active_rule)
        self._node_index[node.id] = node
        self._parent_of[node.id] = parent_id
```

- [ ] **Step 6: Maintain `_parent_of` in `move_node`**

Replace `move_node` (lines 133-145) with:

```python
    def move_node(self, node_id: str, new_parent_id: str) -> None:
        """Reparent ``node_id`` under ``new_parent_id``, recording the active rule."""
        node = self._node_index[node_id]
        new_parent = self._node_index[new_parent_id]
        old_parent = self.parent_of(node_id)
        if old_parent is not None:
            old_parent.children.remove(node)
        new_parent.children.append(node)
        self._parent_of[node_id] = new_parent_id
        if self._active_rule and self._active_rule not in node.metadata.applied_rules:
            node.metadata.applied_rules.append(self._active_rule)
```

- [ ] **Step 7: Maintain `_parent_of` in `remove_node`**

Replace `remove_node` (lines 206-213) with:

```python
    def remove_node(self, node_id: str) -> None:
        """Remove ``node_id`` from its parent and the internal index. Missing id is a no-op."""
        node = self._node_index.pop(node_id, None)
        if node is None:
            return
        parent = self.parent_of(node_id)
        self._parent_of.pop(node_id, None)
        if parent is not None:
            parent.children.remove(node)
```

- [ ] **Step 8: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/topology/test_context_perf.py tests/unit/topology/test_context.py -v`
Expected: PASS — every mutator keeps `_parent_of` consistent; `parent_of` returns the right node even when `children` are scrambled (proves O(1) dict lookup is the source of truth).

- [ ] **Step 9: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 10: Commit**

```bash
git add src/zabbix_automap/topology/context.py tests/unit/topology/test_context_perf.py
git commit -m "$(cat <<'EOF'
perf(topology): inverse parent index for O(1) parent_of (T9/T10)

Replace O(N) scan in _find_parent with a _parent_of dict maintained by add_node, move_node, remove_node, ensure_container, create_reference. Public parent_of becomes a one-line dict lookup.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task C.2 — Cached path-to-node + LCA

**Files:**
- Modify: `src/zabbix_automap/topology/lca.py:1-55` (build path cache once per `finalize_links`)
- Modify: `tests/unit/topology/test_lca.py` (assert cache is built once per call)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/topology/test_lca.py`:

```python
class TestLCACache:
    def test_finalize_links_builds_path_cache_once(self) -> None:
        """The path-to-node cache must be built once per finalize_links call,
        not once per link. We assert by counting calls into the helper that
        builds the cache."""
        from unittest.mock import patch

        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeType,
            TopologyLink,
            TopologyTree,
        )
        from zabbix_automap.topology import lca as lca_mod

        # Build a tiny tree with two leaves and three links between them.
        a = HierarchyNode(id="a", label="a", node_type=NodeType.HOST)
        b = HierarchyNode(id="b", label="b", node_type=NodeType.HOST)
        c = HierarchyNode(id="c", label="c", node_type=NodeType.HOST)
        root = HierarchyNode(
            id="root", label="r", node_type=NodeType.CONTAINER, children=[a, b, c]
        )
        tree = TopologyTree(
            root=root,
            links=[
                TopologyLink(source_id="a", target_id="b", lca_node_id="", in_metric=None, out_metric=None),
                TopologyLink(source_id="b", target_id="c", lca_node_id="", in_metric=None, out_metric=None),
                TopologyLink(source_id="a", target_id="c", lca_node_id="", in_metric=None, out_metric=None),
            ],
        )

        with patch.object(
            lca_mod, "_build_path_cache", wraps=lca_mod._build_path_cache
        ) as wrapped:
            lca_mod.finalize_links(tree)

        assert wrapped.call_count == 1
        for link in tree.links:
            assert link.lca_node_id == "root"

    def test_lca_correctness_with_three_levels(self) -> None:
        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeType,
            TopologyLink,
            TopologyTree,
        )
        from zabbix_automap.topology import lca as lca_mod

        leaf1 = HierarchyNode(id="l1", label="l1", node_type=NodeType.HOST)
        leaf2 = HierarchyNode(id="l2", label="l2", node_type=NodeType.HOST)
        sub_a = HierarchyNode(
            id="sub_a", label="A", node_type=NodeType.CONTAINER, children=[leaf1]
        )
        sub_b = HierarchyNode(
            id="sub_b", label="B", node_type=NodeType.CONTAINER, children=[leaf2]
        )
        root = HierarchyNode(
            id="root",
            label="r",
            node_type=NodeType.CONTAINER,
            children=[sub_a, sub_b],
        )
        tree = TopologyTree(
            root=root,
            links=[
                TopologyLink(
                    source_id="l1",
                    target_id="l2",
                    lca_node_id="",
                    in_metric=None,
                    out_metric=None,
                )
            ],
        )
        lca_mod.finalize_links(tree)
        assert tree.links[0].lca_node_id == "root"
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/topology/test_lca.py::TestLCACache -v`
Expected: FAIL — `_build_path_cache` does not exist; `finalize_links` re-walks the tree per link.

- [ ] **Step 3: Implement cached path-to-node + LCA**

Replace the entire body of `src/zabbix_automap/topology/lca.py` with:

```python
"""Lowest Common Ancestor computation for TopologyLink.lca_node_id.

After all rules have run, ``finalize_links`` walks the tree once to build a
path-to-node cache (id -> [root, ..., id]) and then resolves the LCA of every
link via prefix comparison on the two cached paths. On a 1000-host topology
with 2k links this trims ~2 M operations to ~50 K.
"""

from __future__ import annotations

from zabbix_automap.contracts import HierarchyNode, NodeType, TopologyTree


def compute_lca(tree: TopologyTree, node_id_a: str, node_id_b: str) -> str:
    """Return the id of the lowest common ancestor of two nodes in the tree.

    Convenience entry point for callers that need a one-off LCA outside the
    full ``finalize_links`` flow. Internally builds and discards a cache.
    """
    cache = _build_path_cache(tree.root)
    return _lca_from_cache(cache, node_id_a, node_id_b, tree.root.id)


def finalize_links(tree: TopologyTree) -> None:
    """Fill in lca_node_id on every link that doesn't already have one set."""
    cache = _build_path_cache(tree.root)
    root_id = tree.root.id
    for link in tree.links:
        if not link.lca_node_id:
            link.lca_node_id = _lca_from_cache(
                cache, link.source_id, link.target_id, root_id
            )


def _build_path_cache(root: HierarchyNode) -> dict[str, list[str]]:
    """DFS the tree once, returning ``id -> [root, ..., id]`` paths."""
    cache: dict[str, list[str]] = {}
    _build_path_cache_walk(root, [], cache)
    return cache


def _build_path_cache_walk(
    node: HierarchyNode, prefix: list[str], cache: dict[str, list[str]]
) -> None:
    new_prefix = [*prefix, node.id]
    cache[node.id] = new_prefix
    for child in node.children:
        _build_path_cache_walk(child, new_prefix, cache)


def _lca_from_cache(
    cache: dict[str, list[str]],
    node_id_a: str,
    node_id_b: str,
    root_id: str,
) -> str:
    """Resolve the LCA from two cached root-to-node paths."""
    path_a = cache.get(node_id_a)
    path_b = cache.get(node_id_b)
    if path_a is None or path_b is None:
        return root_id
    common = root_id
    for a, b in zip(path_a, path_b, strict=False):
        if a == b:
            common = a
        else:
            break
    return common


def prune_empty_containers(tree: TopologyTree) -> int:
    """Remove all empty CONTAINER nodes from the tree (recursive).

    Pruning is bottom-up: a container's child-count is checked AFTER
    pruning its descendants, so containers that become empty due to
    pruning lower levels are also caught.

    The root container is NEVER pruned, even if empty.

    Returns: count of containers removed.
    """
    return _prune_recursive(tree.root, is_root=True)


def _prune_recursive(node: HierarchyNode, *, is_root: bool) -> int:
    """Prune empty container descendants. Returns count pruned."""
    del is_root
    if not node.children:
        return 0
    count = 0
    for child in node.children:
        count += _prune_recursive(child, is_root=False)
    new_children = [
        c for c in node.children if c.node_type != NodeType.CONTAINER or c.children
    ]
    count += len(node.children) - len(new_children)
    node.children = new_children
    return count
```

- [ ] **Step 4: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/topology/test_lca.py -v`
Expected: PASS — cache built once per `finalize_links`; correctness preserved.

- [ ] **Step 5: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/topology/lca.py tests/unit/topology/test_lca.py
git commit -m "$(cat <<'EOF'
perf(topology): cache path-to-node across finalize_links (T11)

finalize_links now builds the id->path cache once per call and resolves every link's LCA via prefix comparison on cached paths. compute_lca remains as a one-off entry point.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task C.3 — Phase C regression sweep

**Files:**
- (no source changes — pure regression run)

- [ ] **Step 1: Run full QA gate**

Run: `scripts/qa.sh`
Expected: PASS.

- [ ] **Step 2: Commit any tidy-ups**

If any rule (e.g. one that still calls a removed `_find_parent`) was missed, fix it now and:

```bash
git add -p
git commit -m "$(cat <<'EOF'
chore(qa): tidy Phase C perf regressions

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

(Skip if no fix was needed.)

**Phase C done when:**
- [ ] T9/T10 (parent index) — C1 closed.
- [ ] T11 (cached LCA) — C2 closed.
- [ ] `scripts/qa.sh` exits 0.

---

## Phase D — DSL wiring

**Orientation.** Phase D consumes A1 (single rule registry). The declarative DSL exists in `topology/declarative.py` since the original refactor but the pipeline had no path to instantiate it from YAML. D1 teaches `Pipeline._make_rule_entry` to recognise `rule: declarative` and route the params through `DeclarativeRuleSpec`. D2 adds an integration scenario. D3 documents the user-facing surface.

### Task D.1 — `Pipeline._make_rule_entry` handles `rule: declarative`

**Files:**
- Modify: `src/zabbix_automap/pipeline.py:314-321` (extend `_make_rule_entry`)
- Modify: `src/zabbix_automap/pipeline.py:84-85` (add import for `DeclarativeRule`/`DeclarativeRuleSpec`)
- Modify: `tests/unit/test_pipeline.py` (add declarative-rule unit test)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/test_pipeline.py`:

```python
class TestDeclarativeRuleWiring:
    def test_make_rule_entry_routes_declarative_to_DeclarativeRule(self) -> None:
        from pydantic import BaseModel

        from zabbix_automap.config.app import TopologyRuleConfig
        from zabbix_automap.pipeline import Pipeline
        from zabbix_automap.topology.declarative import DeclarativeRule

        cfg = TopologyRuleConfig(
            rule="declarative",
            params={
                "name": "ha_pair",
                "priority": 150,
                "match": {"role": "router"},
                "action": {
                    "group_by": "city",
                    "create_container": {"label_template": "HA: ${city}"},
                },
            },
            enabled=True,
        )
        entry = Pipeline._make_rule_entry(cfg)
        assert isinstance(entry.rule, DeclarativeRule)
        assert entry.rule.name == "ha_pair"
        assert entry.rule.priority == 150
        assert isinstance(entry.params, BaseModel)  # empty BaseModel placeholder

    def test_make_rule_entry_unknown_rule_still_raises(self) -> None:
        import pytest

        from zabbix_automap.config.app import TopologyRuleConfig
        from zabbix_automap.pipeline import Pipeline

        cfg = TopologyRuleConfig(rule="not.a.rule", params={}, enabled=True)
        with pytest.raises(ValueError, match="Unknown topology rule"):
            Pipeline._make_rule_entry(cfg)
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/test_pipeline.py::TestDeclarativeRuleWiring -v`
Expected: FAIL — `_make_rule_entry` raises "Unknown topology rule: declarative".

- [ ] **Step 3: Add `DeclarativeRule`/`DeclarativeRuleSpec` import**

In `src/zabbix_automap/pipeline.py`, immediately after the `from zabbix_automap.topology.engine import RuleEntry, TopologyEngine` import, add:

```python
from zabbix_automap.topology.declarative import DeclarativeRule, DeclarativeRuleSpec
```

- [ ] **Step 4: Extend `_make_rule_entry` to handle `rule: declarative`**

Replace `_make_rule_entry` with:

```python
    @staticmethod
    def _make_rule_entry(rule_cfg: TopologyRuleConfig) -> RuleEntry:
        if rule_cfg.rule == "declarative":
            spec = DeclarativeRuleSpec.model_validate(rule_cfg.params)
            return RuleEntry(
                rule=DeclarativeRule(spec),
                params=BaseModel(),
                enabled=rule_cfg.enabled,
            )
        spec_entry = RULES.get(rule_cfg.rule)
        if spec_entry is None:
            raise ValueError(f"Unknown topology rule: {rule_cfg.rule}")
        params = spec_entry.params_cls.model_validate(rule_cfg.params)
        return RuleEntry(
            rule=spec_entry.rule_cls(),
            params=params,
            enabled=rule_cfg.enabled,
        )
```

- [ ] **Step 5: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/test_pipeline.py -v -k "Declarative"`
Expected: PASS — declarative rules wired; unknown rules still raise.

- [ ] **Step 6: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add src/zabbix_automap/pipeline.py tests/unit/test_pipeline.py
git commit -m "$(cat <<'EOF'
feat(pipeline): wire declarative rules from YAML config (T7)

Pipeline._make_rule_entry now handles rule: declarative — validates DeclarativeRuleSpec, instantiates DeclarativeRule, passes empty BaseModel for protocol compliance.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task D.2 — Integration test for declarative rule

**Files:**
- Modify: `tests/integration/test_visual.py` (add scenario using `config_declarative.yaml`)
- Create: `tests/integration/fixtures/config_declarative.yaml` (or wherever the test currently loads visuals)

- [ ] **Step 1: Write the failing integration test**

Append to `tests/integration/test_visual.py` (or its companion `tests/integration/test_pipeline.py` if the visual file is purely Playwright-driven):

```python
class TestDeclarativeRuleIntegration:
    def test_declarative_rule_groups_routers_by_ha_pair_id(
        self, tmp_path, fake_pipeline
    ):
        """A declarative rule grouping routers by tag.ha_pair_id must
        materialise a container labelled with that pair id."""
        # `fake_pipeline` is the existing fixture that builds a Pipeline
        # against a CapturingMapRenderer. Adapt to whatever fixture name is
        # in use; the new code path is the YAML config below.
        config_yaml = """
        source:
          type: zabbix
        renderer:
          type: zabbix_sysmap
        topology:
          rules:
            - rule: initial_placement
              params:
                grouping_field_path: ["city"]
            - rule: declarative
              params:
                name: ha_pair
                priority: 150
                match:
                  role: router
                  tag: {ha_pair: "true"}
                action:
                  group_by: tag.ha_pair_id
                  create_container:
                    label_template: "HA Pair: ${group_value}"
        output:
          unscoped_map: true
        """
        # Run the pipeline against two router hosts both tagged ha_pair=true,
        # ha_pair_id=alpha. Assert: the produced tree has a container with
        # label 'HA Pair: alpha' under the city container.
        report = fake_pipeline(
            config_yaml=config_yaml,
            hosts=[
                _router_host(
                    technical_name="r1",
                    city="Moscow",
                    tags={"ha_pair": ["true"], "ha_pair_id": ["alpha"]},
                ),
                _router_host(
                    technical_name="r2",
                    city="Moscow",
                    tags={"ha_pair": ["true"], "ha_pair_id": ["alpha"]},
                ),
            ],
        )
        labels = {n.label for n in report.tree_nodes}
        assert "HA Pair: alpha" in labels
```

(If the integration test scaffolding uses files instead of inline YAML, write `tests/integration/fixtures/config_declarative.yaml` with the same content and load it with the existing fixture loader. Match the existing test style in the file.)

- [ ] **Step 2: Run integration test, expect fail**

Run: `.venv/bin/pytest tests/integration/test_visual.py::TestDeclarativeRuleIntegration -v`
Expected: FAIL — until the test scaffolding (`fake_pipeline`, `_router_host`) is in place. Add helpers if missing, copying patterns from existing tests in the same file. With D1 already landed, the runtime wiring works; only fixture plumbing should fail.

- [ ] **Step 3: Wire any missing test fixtures**

If the integration suite lacks an inline-YAML pipeline fixture, add a helper in `tests/integration/conftest.py`:

```python
@pytest.fixture
def fake_pipeline():
    import yaml

    from zabbix_automap.config.app import AppConfig
    from zabbix_automap.pipeline import Pipeline
    from zabbix_automap.renderers._testing import CapturingMapRenderer
    from zabbix_automap.sources._testing import FakeMonitoringSource

    def _run(*, config_yaml: str, hosts):
        cfg = AppConfig.model_validate(yaml.safe_load(config_yaml))
        source = FakeMonitoringSource(hosts=hosts)
        renderer = CapturingMapRenderer()
        pipeline = Pipeline(cfg, source=source, renderer=renderer)
        pipeline.run()
        return renderer.last_plan  # whatever attribute the capturing renderer exposes

    return _run
```

- [ ] **Step 4: Run integration test, expect pass**

Run: `.venv/bin/pytest tests/integration/test_visual.py::TestDeclarativeRuleIntegration -v`
Expected: PASS — declarative rule materialises the HA pair container.

- [ ] **Step 5: Run full check (excluding visual gate)**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add tests/integration/test_visual.py tests/integration/conftest.py
git commit -m "$(cat <<'EOF'
test(integration): cover declarative rule wired through Pipeline (T7)

A declarative rule grouping routers by tag.ha_pair_id materialises a 'HA Pair: <id>' container under the city container.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task D.3 — Document declarative rules

**Files:**
- Modify: `docs/plugins.md` (add "Declarative rules" section)

- [ ] **Step 1: Append the documentation section**

Append to `docs/plugins.md`:

```markdown
## Declarative rules

For simple groupings that do not warrant a new Python rule file, the `declarative`
rule type lets users add custom topology behaviour from YAML.

### Example

```yaml
topology:
  rules:
    - rule: declarative
      params:
        name: "ha_pair"
        priority: 150
        match:
          role: "router"
          tag: {ha_pair: "true"}
        action:
          group_by: "tag.ha_pair_id"
          create_container:
            label_template: "HA Pair: ${ha_pair_id}"
```

### Supported fields

#### `match`

| Key | Type | Notes |
|---|---|---|
| `role` | `string \| null` | Matches `host.role.value`. |
| `tag` | `dict[str, str] \| null` | All entries must hold (logical AND). Multi-tag matching is one pair per rule in v1. |

#### `action`

| Key | Type | Notes |
|---|---|---|
| `group_by` | `string` | One of: `"location"`, `"city"`, `"role"`, `"segment"`, `"tag.<key>"`, `"extras.<key>"`. |
| `create_container.label_template` | `string` | `string.Template` with `${group_value}` plus any defined semantic field on the matched host (`${location}`, `${city}`, `${role}`, `${segment}`). Unknown placeholders pass through. |

### Limitations (v1)

- No link actions — declarative rules can only create containers and move hosts.
- No multi-tag matching — only one `tag: {key: value}` pair per match clause.
- No predicate functions — only equality matches on role/tag/group_by.

For richer behaviour, write a Python rule and register it in `RULES`.
```

- [ ] **Step 2: Verify docs render correctly**

Run: `grep -nE "TBD|TODO|FIXME" docs/plugins.md`
Expected: no matches.

- [ ] **Step 3: Commit**

```bash
git add docs/plugins.md
git commit -m "$(cat <<'EOF'
docs(plugins): document declarative rule syntax and limits (T7)

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

**Phase D done when:**
- [ ] T7 (declarative DSL wired) — D1/D2/D3 closed.
- [ ] `scripts/qa.sh` exits 0.

---

## Phase E — Layout

**Orientation.** Phase E pulls layout decisions out of hard-coded constants and dict-typed metadata. E1 makes `REFERENCE` a leaf type (currently nested as a container, breaking sizing). E2 makes per-row max height the unit of vertical packing. E3 memoises leaf size computation so the icon-size search loop stops re-walking subtrees. E4 makes padding depth-aware. E5 introduces `geometry_hint` so gateways' "below the rest" placement no longer requires a `node_type == GATEWAY` branch. E6 routes font metrics through `RendererCapabilities` so a non-Zabbix renderer can plug in different text-budget assumptions. E7 expresses the layout invariants as Hypothesis property tests — these become the regression net for every future layout tweak.

### Task E.1 — `REFERENCE` is a leaf type

**Files:**
- Modify: `src/zabbix_automap/layout/adaptive.py:35-37` (add `REFERENCE` to `_LEAF_TYPES`)
- Modify: `tests/unit/layout/test_adaptive_algorithm.py` (extend with reference-leaf assertion)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/layout/test_adaptive_algorithm.py`:

```python
class TestReferenceIsLeaf:
    def test_reference_node_sized_as_leaf(self) -> None:
        """A REFERENCE node should size to host_size, not to the container box.

        Currently REFERENCE is treated as a non-leaf and inherits container
        sizing — its width/height become the min-container values, which
        overlaps with adjacent leaves at small icon sizes.
        """
        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeType,
            RendererCapabilities,
            TopologyTree,
        )
        from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm

        ref = HierarchyNode(
            id="ref:host:1@root", label="r1", node_type=NodeType.REFERENCE
        )
        host = HierarchyNode(id="host:1", label="h1", node_type=NodeType.HOST)
        root = HierarchyNode(
            id="root", label="r", node_type=NodeType.CONTAINER, children=[host, ref]
        )
        tree = TopologyTree(root=root)
        layout = AdaptiveLayoutAlgorithm(host_size=48)
        caps = RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
        )
        result = layout.compute(tree, capabilities=caps)
        # Both leaves must end up at the same height (= host_size at scale).
        host_h = host.geometry.height
        ref_h = ref.geometry.height
        assert host_h == ref_h
```

- [ ] **Step 2: Run test, expect fail**

Run: `.venv/bin/pytest tests/unit/layout/test_adaptive_algorithm.py::TestReferenceIsLeaf -v`
Expected: FAIL — `REFERENCE` is sized as a container (`min_container_height`).

- [ ] **Step 3: Add `REFERENCE` to `_LEAF_TYPES`**

In `src/zabbix_automap/layout/adaptive.py`, replace lines 35-37 with:

```python
# Node types rendered as a single icon (not a container rectangle).
_LEAF_TYPES: frozenset[NodeType] = frozenset(
    {
        NodeType.HOST,
        NodeType.GATEWAY,
        NodeType.INTERNET,
        NodeType.LOCALNET,
        NodeType.REFERENCE,
    }
)
```

- [ ] **Step 4: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/layout/test_adaptive_algorithm.py -v`
Expected: PASS.

- [ ] **Step 5: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/layout/adaptive.py tests/unit/layout/test_adaptive_algorithm.py
git commit -m "$(cat <<'EOF'
fix(layout): REFERENCE counts as a leaf type (L1)

References render as a single icon and now size identically to HOST/GATEWAY/INTERNET/LOCALNET, fixing overlap when references and hosts are siblings.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task E.2 — Per-row max height for grid layout

**Files:**
- Modify: `src/zabbix_automap/layout/adaptive.py:201-223` (rewrite `_grid_dims` to use per-row max)
- Modify: `tests/unit/layout/test_adaptive_algorithm.py` (assert mixed-height grids pack correctly)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/layout/test_adaptive_algorithm.py`:

```python
class TestPerRowMaxHeight:
    def test_short_row_does_not_inherit_tall_row_height(self) -> None:
        """A grid with two rows of different heights must use each row's
        own max, not the global max. Otherwise tall containers waste pixels
        in unrelated short rows."""
        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeType,
            RendererCapabilities,
            TopologyTree,
        )
        from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm

        # Row 1: two hosts (short).
        # Row 2: a tall sub-container.
        h1 = HierarchyNode(id="h1", label="h1", node_type=NodeType.HOST)
        h2 = HierarchyNode(id="h2", label="h2", node_type=NodeType.HOST)
        deep_leaf = HierarchyNode(id="d1", label="d1", node_type=NodeType.HOST)
        deep = HierarchyNode(
            id="deep",
            label="Deep",
            node_type=NodeType.CONTAINER,
            children=[deep_leaf],
        )
        root = HierarchyNode(
            id="root",
            label="r",
            node_type=NodeType.CONTAINER,
            children=[h1, h2, deep],
        )
        tree = TopologyTree(root=root)
        layout = AdaptiveLayoutAlgorithm(
            host_size=48, padding=20, max_columns=2, auto_size=True
        )
        caps = RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
        )
        result = layout.compute(tree, capabilities=caps)
        # Total root height should be tighter than 2 * deep.height + paddings,
        # which would be the global-max behaviour. We assert the bound is
        # strictly less than that envelope.
        worst_case = 2 * deep.geometry.height + 3 * 20
        assert root.geometry.height < worst_case
```

- [ ] **Step 2: Run test, expect fail**

Run: `.venv/bin/pytest tests/unit/layout/test_adaptive_algorithm.py::TestPerRowMaxHeight -v`
Expected: FAIL — `_grid_dims` uses `max(rects[id(n)].height for n in items)` globally.

- [ ] **Step 3: Rewrite `_grid_dims` to use per-row max heights**

In `src/zabbix_automap/layout/adaptive.py`, replace `_grid_dims` (the closure inside `_compute_size`, lines 201-223) with:

```python
        def _grid_dims(items: list[ContractsHierarchyNode]) -> tuple[int, int]:
            if not items:
                return 0, 0
            cols = self._effective_max_cols(node, len(items), root_max_columns)
            rows = math.ceil(len(items) / cols)

            leaf_items = [n for n in items if n.node_type in _LEAF_TYPES]
            max_leaf_w = max(
                (self._leaf_cell_width(n, host_size) for n in leaf_items),
                default=0,
            )

            row_heights: list[int] = []
            max_row_w = 0
            for row_idx in range(rows):
                row_slice = items[row_idx * cols : (row_idx + 1) * cols]
                row_w = sum(
                    (max_leaf_w if n.node_type in _LEAF_TYPES else rects[id(n)].width)
                    + padding
                    for n in row_slice
                )
                max_row_w = max(max_row_w, row_w)
                row_heights.append(
                    max(rects[id(n)].height for n in row_slice)
                )
            total_h = sum(row_heights) + padding * len(row_heights)
            return max_row_w, total_h
```

- [ ] **Step 4: Update `_place_children` to track per-row height**

In `_place_children`, the current code already maintains `row_height = max(row_height, child_rect.height)`, which is per-row. Verify it advances the cursor by that amount when wrapping (it does at lines 283-287). No change needed.

- [ ] **Step 5: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/layout/test_adaptive_algorithm.py -v`
Expected: PASS.

- [ ] **Step 6: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add src/zabbix_automap/layout/adaptive.py tests/unit/layout/test_adaptive_algorithm.py
git commit -m "$(cat <<'EOF'
fix(layout): per-row max height in grid sizing (L3)

_grid_dims computes per-row max heights; total height = sum of row maxes plus padding. Mixed-height children no longer inflate every row to the global max.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task E.3 — Memoise `_compute_size` for leaf nodes

**Files:**
- Modify: `src/zabbix_automap/layout/adaptive.py:151-238` (add per-(host_size, node_id) leaf cache; clear at top of `compute`)
- Modify: `tests/unit/layout/test_adaptive_algorithm.py` (assert leaf width recomputed at most once per icon size)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/layout/test_adaptive_algorithm.py`:

```python
class TestLeafSizeMemo:
    def test_leaf_cell_width_called_once_per_icon_size(self) -> None:
        """In fixed-canvas mode the layout searches several icon sizes; for
        each size, _leaf_cell_width on the same leaf should be called at most
        once thanks to the cache."""
        from unittest.mock import patch

        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeType,
            RendererCapabilities,
            TopologyTree,
        )
        from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm

        leaves = [
            HierarchyNode(id=f"h{i}", label=f"h{i}", node_type=NodeType.HOST)
            for i in range(8)
        ]
        root = HierarchyNode(
            id="root",
            label="r",
            node_type=NodeType.CONTAINER,
            children=leaves,
        )
        tree = TopologyTree(root=root)
        layout = AdaptiveLayoutAlgorithm()
        caps = RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
        )
        with patch.object(
            layout, "_leaf_cell_width", wraps=layout._leaf_cell_width
        ) as wrapped:
            layout.compute(tree, capabilities=caps)
        # The fixed-canvas search tries 5 icon sizes (24, 48, 64, 96, 128).
        # Without the cache, _leaf_cell_width is called per leaf, per size,
        # per (size_pass * column_pass). With the cache it runs once per
        # (icon_size, node) pair AT MOST. For 8 leaves * 5 sizes = 40 calls
        # max; without cache it climbs into the hundreds.
        assert wrapped.call_count <= 8 * 5
```

- [ ] **Step 2: Run test, expect fail**

Run: `.venv/bin/pytest tests/unit/layout/test_adaptive_algorithm.py::TestLeafSizeMemo -v`
Expected: FAIL — `_leaf_cell_width` is called inside both `_grid_dims` and `_place_children`, and across many `root_cols` retries; call count exceeds the bound.

- [ ] **Step 3: Add the leaf-width cache**

In `src/zabbix_automap/layout/adaptive.py`, add an instance-level cache cleared at the top of `compute`:

```python
    def compute(self, tree: TopologyTree, capabilities: RendererCapabilities) -> LayoutResult:
        del capabilities  # reserved for future per-renderer label-space heuristics
        self._leaf_cell_cache: dict[tuple[int, str], int] = {}
        if self._auto_size:
            return self._compute_auto_size(tree)
        return self._compute_fixed_canvas(tree)
```

Replace `_leaf_cell_width` with the memoised version:

```python
    def _leaf_cell_width(self, node: ContractsHierarchyNode, host_size: int) -> int:
        cache_key = (host_size, node.id)
        cached = self._leaf_cell_cache.get(cache_key)
        if cached is not None:
            return cached
        lines = node.label.split("\n")
        label_w = max(len(line) * _CHAR_PX for line in lines)
        result = max(host_size, label_w)
        self._leaf_cell_cache[cache_key] = result
        return result
```

- [ ] **Step 4: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/layout/test_adaptive_algorithm.py -v`
Expected: PASS — call count is now bounded by `(icon_sizes * leaves)`.

- [ ] **Step 5: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/layout/adaptive.py tests/unit/layout/test_adaptive_algorithm.py
git commit -m "$(cat <<'EOF'
perf(layout): memoise leaf cell width across icon-size search (L2)

A per-(host_size, node_id) cache cleared at the top of compute() reduces _leaf_cell_width call count from O(sizes * cols * leaves * passes) to O(sizes * leaves) for typical topologies.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task E.4 — Padding-per-depth

**Files:**
- Modify: `src/zabbix_automap/layout/adaptive.py:65-84` (extend `__init__` with `padding_by_depth`)
- Modify: `src/zabbix_automap/layout/adaptive.py:151-307` (thread `depth` through `_compute_size`/`_place_children`)
- Modify: `tests/unit/layout/test_adaptive_algorithm.py` (assert depth-dependent padding)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/layout/test_adaptive_algorithm.py`:

```python
class TestPaddingByDepth:
    def test_outer_padding_larger_than_inner(self) -> None:
        """With padding_by_depth=[40, 16], the root's children sit further from
        each other than the deeper containers' children."""
        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeType,
            RendererCapabilities,
            TopologyTree,
        )
        from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm

        inner1 = HierarchyNode(id="i1", label="i1", node_type=NodeType.HOST)
        inner2 = HierarchyNode(id="i2", label="i2", node_type=NodeType.HOST)
        block_a = HierarchyNode(
            id="a",
            label="A",
            node_type=NodeType.CONTAINER,
            children=[inner1, inner2],
        )
        outer1 = HierarchyNode(id="o1", label="o1", node_type=NodeType.HOST)
        root = HierarchyNode(
            id="root",
            label="r",
            node_type=NodeType.CONTAINER,
            children=[block_a, outer1],
        )
        tree = TopologyTree(root=root)
        layout = AdaptiveLayoutAlgorithm(
            padding_by_depth=[40, 16], host_size=24, auto_size=True
        )
        caps = RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
        )
        layout.compute(tree, capabilities=caps)
        # Root (depth 0) uses padding 40; block_a (depth 1) uses padding 16.
        gap_root_to_block = block_a.geometry.x - root.geometry.x
        gap_block_to_inner = inner1.geometry.x - block_a.geometry.x
        assert gap_root_to_block > gap_block_to_inner

    def test_padding_by_depth_clamps_for_deeper_levels(self) -> None:
        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeType,
            RendererCapabilities,
            TopologyTree,
        )
        from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm

        # Build 4 levels deep: root -> L1 -> L2 -> L3 -> leaf
        leaf = HierarchyNode(id="l", label="l", node_type=NodeType.HOST)
        l3 = HierarchyNode(
            id="l3", label="l3", node_type=NodeType.CONTAINER, children=[leaf]
        )
        l2 = HierarchyNode(
            id="l2", label="l2", node_type=NodeType.CONTAINER, children=[l3]
        )
        l1 = HierarchyNode(
            id="l1", label="l1", node_type=NodeType.CONTAINER, children=[l2]
        )
        root = HierarchyNode(
            id="root", label="r", node_type=NodeType.CONTAINER, children=[l1]
        )
        tree = TopologyTree(root=root)
        layout = AdaptiveLayoutAlgorithm(
            padding_by_depth=[40, 30], host_size=24, auto_size=True
        )
        caps = RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
        )
        # No exception means clamping at depth >= 1 worked (uses index 1 = 30).
        layout.compute(tree, capabilities=caps)
        assert leaf.geometry is not None
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/layout/test_adaptive_algorithm.py::TestPaddingByDepth -v`
Expected: FAIL — `AdaptiveLayoutAlgorithm.__init__` rejects `padding_by_depth`.

- [ ] **Step 3: Add `padding_by_depth` to `__init__`**

In `src/zabbix_automap/layout/adaptive.py`, replace `__init__` (lines 65-84) with:

```python
    def __init__(
        self,
        *,
        padding: int = 40,
        padding_by_depth: list[int] | None = None,
        host_size: int = 48,
        min_container_width: int = 200,
        min_container_height: int = 150,
        max_columns: int = 6,
        map_width: int = 1920,
        map_height: int = 1080,
        auto_size: bool = False,
    ) -> None:
        self._padding = padding
        self._padding_by_depth = padding_by_depth
        self._host_size = host_size
        self._min_container_width = min_container_width
        self._min_container_height = min_container_height
        self._max_columns = max_columns
        self._map_width = map_width
        self._map_height = map_height
        self._auto_size = auto_size

    def _padding_at_depth(self, depth: int) -> int:
        if self._padding_by_depth is None:
            return self._padding
        idx = min(depth, len(self._padding_by_depth) - 1)
        return self._padding_by_depth[idx]
```

- [ ] **Step 4: Thread `depth` through `_compute_size` and `_place_children`**

Replace `_lay_out` (lines 151-168) with:

```python
    def _lay_out(
        self,
        tree: TopologyTree,
        *,
        host_size: int,
        root_max_columns: int | None,
    ) -> dict[int, _Rect]:
        rects: dict[int, _Rect] = {}
        self._compute_size(tree.root, rects, host_size, root_max_columns, depth=0)
        rects[id(tree.root)].x = 0
        rects[id(tree.root)].y = 0
        self._place_children(tree.root, rects, host_size, root_max_columns, depth=0)
        return rects
```

Replace `_compute_size` (lines 180-233) with:

```python
    def _compute_size(
        self,
        node: ContractsHierarchyNode,
        rects: dict[int, _Rect],
        host_size: int,
        root_max_columns: int | None,
        depth: int,
    ) -> None:
        rect = rects.setdefault(id(node), _Rect())

        if node.node_type in _LEAF_TYPES:
            rect.width = host_size
            rect.height = host_size
            return

        for child in node.children:
            self._compute_size(
                child, rects, host_size, root_max_columns, depth=depth + 1
            )

        regular = [c for c in node.children if c.node_type != NodeType.GATEWAY]
        gateways = [c for c in node.children if c.node_type == NodeType.GATEWAY]
        padding = self._padding_at_depth(depth)

        def _grid_dims(items: list[ContractsHierarchyNode]) -> tuple[int, int]:
            if not items:
                return 0, 0
            cols = self._effective_max_cols(node, len(items), root_max_columns)
            rows = math.ceil(len(items) / cols)

            leaf_items = [n for n in items if n.node_type in _LEAF_TYPES]
            max_leaf_w = max(
                (self._leaf_cell_width(n, host_size) for n in leaf_items),
                default=0,
            )

            row_heights: list[int] = []
            max_row_w = 0
            for row_idx in range(rows):
                row_slice = items[row_idx * cols : (row_idx + 1) * cols]
                row_w = sum(
                    (max_leaf_w if n.node_type in _LEAF_TYPES else rects[id(n)].width)
                    + padding
                    for n in row_slice
                )
                max_row_w = max(max_row_w, row_w)
                row_heights.append(
                    max(rects[id(n)].height for n in row_slice)
                )
            total_h = sum(row_heights) + padding * len(row_heights)
            return max_row_w, total_h

        reg_w, reg_h = _grid_dims(regular)
        gw_w, gw_h = _grid_dims(gateways)

        inner_w = max(reg_w, gw_w, self._min_container_width - 2 * padding)
        inner_h = reg_h + (padding + gw_h + _LABEL_BELOW_ICON_PX if gateways else 0)
        inner_h = max(inner_h, self._min_container_height - 2 * padding)

        rect.width = inner_w + 2 * padding
        rect.height = inner_h + 2 * padding
```

Replace `_place_children` (lines 240-300) with:

```python
    def _place_children(
        self,
        node: ContractsHierarchyNode,
        rects: dict[int, _Rect],
        host_size: int,
        root_max_columns: int | None,
        depth: int,
    ) -> None:
        if node.node_type in _LEAF_TYPES:
            return

        regular = [c for c in node.children if c.node_type != NodeType.GATEWAY]
        gateways = [c for c in node.children if c.node_type == NodeType.GATEWAY]
        padding = self._padding_at_depth(depth)
        node_rect = rects[id(node)]

        cols = (
            self._effective_max_cols(node, len(regular), root_max_columns)
            if regular
            else 1
        )

        leaf_children = [c for c in regular if c.node_type in _LEAF_TYPES]
        max_leaf_cell_w = max(
            (self._leaf_cell_width(c, host_size) for c in leaf_children),
            default=0,
        )

        cursor_x = node_rect.x + padding
        cursor_y = node_rect.y + padding
        col = 0
        row_height = 0

        for child in regular:
            child_rect = rects[id(child)]
            if child.node_type in _LEAF_TYPES:
                child_rect.x = cursor_x + (max_leaf_cell_w - host_size) // 2
                child_rect.y = cursor_y
                row_height = max(row_height, child_rect.height)
                col += 1
                cursor_x += max_leaf_cell_w + padding
            else:
                child_rect.x = cursor_x
                child_rect.y = cursor_y
                row_height = max(row_height, child_rect.height)
                col += 1
                cursor_x += child_rect.width + padding

            if col >= cols:
                col = 0
                cursor_x = node_rect.x + padding
                cursor_y += row_height + padding
                row_height = 0

        if gateways:
            gw_y = (
                node_rect.y + node_rect.height - padding - host_size - _LABEL_BELOW_ICON_PX
            )
            total_w = (
                sum(rects[id(g)].width for g in gateways) + padding * (len(gateways) - 1)
            )
            gw_x = node_rect.x + (node_rect.width - total_w) // 2
            for gw in gateways:
                gw_rect = rects[id(gw)]
                gw_rect.x = gw_x
                gw_rect.y = gw_y
                gw_x += gw_rect.width + padding

        for child in node.children:
            self._place_children(
                child, rects, host_size, root_max_columns, depth=depth + 1
            )
```

- [ ] **Step 5: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/layout/test_adaptive_algorithm.py -v`
Expected: PASS — depth-dependent padding works; clamping at deeper levels works.

- [ ] **Step 6: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add src/zabbix_automap/layout/adaptive.py tests/unit/layout/test_adaptive_algorithm.py
git commit -m "$(cat <<'EOF'
feat(layout): padding-per-depth in AdaptiveLayoutAlgorithm (L4)

Optional padding_by_depth list overrides the single padding constant. The current depth is threaded through _compute_size and _place_children. Default None preserves legacy behaviour (single padding everywhere).

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task E.5 — `geometry_hint` on NodeMetadata

**Files:**
- Modify: `src/zabbix_automap/contracts/topology.py:35-50` (add `geometry_hint`)
- Modify: `src/zabbix_automap/topology/rules/initial_placement.py:99-106` (stamp `geometry_hint="bottom"` on gateway)
- Modify: `src/zabbix_automap/layout/adaptive.py:240-300` (read `geometry_hint` instead of branching on `NodeType.GATEWAY`)
- Modify: `tests/unit/layout/test_adaptive_algorithm.py` (test hint-driven placement)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/contracts/test_topology.py`:

```python
class TestGeometryHint:
    def test_geometry_hint_defaults_to_none(self) -> None:
        from zabbix_automap.contracts.topology import NodeMetadata

        meta = NodeMetadata()
        assert meta.geometry_hint is None

    def test_geometry_hint_accepts_documented_values(self) -> None:
        from zabbix_automap.contracts.topology import NodeMetadata

        for value in ("bottom", "edge", "center"):
            meta = NodeMetadata(geometry_hint=value)
            assert meta.geometry_hint == value
```

Append to `tests/unit/layout/test_adaptive_algorithm.py`:

```python
class TestGeometryHintBottom:
    def test_node_with_hint_bottom_placed_below_regular_children(self) -> None:
        """A non-gateway node with geometry_hint='bottom' must be placed at
        the bottom of its parent (same logic as gateways), independent of
        node_type."""
        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeMetadata,
            NodeType,
            RendererCapabilities,
            TopologyTree,
        )
        from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm

        regular = HierarchyNode(
            id="r1", label="r1", node_type=NodeType.HOST, metadata=NodeMetadata()
        )
        edge = HierarchyNode(
            id="e1",
            label="e1",
            node_type=NodeType.HOST,
            metadata=NodeMetadata(geometry_hint="bottom"),
        )
        root = HierarchyNode(
            id="root",
            label="r",
            node_type=NodeType.CONTAINER,
            children=[regular, edge],
        )
        tree = TopologyTree(root=root)
        layout = AdaptiveLayoutAlgorithm(host_size=48, auto_size=True)
        caps = RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
        )
        layout.compute(tree, capabilities=caps)
        assert edge.geometry.y > regular.geometry.y
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/contracts/test_topology.py::TestGeometryHint tests/unit/layout/test_adaptive_algorithm.py::TestGeometryHintBottom -v`
Expected: FAIL — `geometry_hint` not on `NodeMetadata`; layout still branches on `NodeType.GATEWAY`.

- [ ] **Step 3: Add `geometry_hint` to `NodeMetadata`**

In `src/zabbix_automap/contracts/topology.py`, replace `NodeMetadata` with:

```python
@dataclass
class NodeMetadata:
    """Typed metadata. Replaces dict[str, object] from old models.HierarchyNode.

    See ``docs/contracts.md`` for the full set of conventions for ``kind`` and
    ``geometry_hint``.
    """

    host: EnrichedHost | None = None
    source_node_id: str | None = None
    applied_rules: list[str] = field(default_factory=list)
    kind: str | None = None
    extra: dict[str, str] = field(default_factory=dict)
    geometry_hint: str | None = None  # "bottom" | "edge" | "center" | None
```

- [ ] **Step 4: Stamp `geometry_hint="bottom"` on gateway nodes in `initial_placement`**

In `src/zabbix_automap/topology/rules/initial_placement.py`, replace lines 98-106 with:

```python
            role_value = _level_value(host, "role")
            is_gateway = role_value in gateway_roles
            node_type = NodeType.GATEWAY if is_gateway else NodeType.HOST
            metadata = NodeMetadata(
                host=host,
                geometry_hint="bottom" if is_gateway else None,
            )
            node = HierarchyNode(
                id=f"host:{host.raw.host_id}",
                label=_host_label(host),
                node_type=node_type,
                metadata=metadata,
            )
            ctx.add_node(node, container_id)
```

- [ ] **Step 5: Use `geometry_hint` in layout**

In `src/zabbix_automap/layout/adaptive.py`, replace the `regular` / `gateways` partition logic in both `_compute_size` (line ~197) and `_place_children` (line ~250) with helpers reading `geometry_hint`:

Add this helper at module level after `_LEAF_TYPES`:

```python
def _is_bottom_hinted(node: ContractsHierarchyNode) -> bool:
    """A node is laid out at the bottom of its parent if it carries
    ``geometry_hint='bottom'`` OR is a legacy ``NodeType.GATEWAY``.

    The GATEWAY check is retained so existing callers still get the
    bottom-row treatment without setting the hint explicitly; new producers
    should set ``geometry_hint='bottom'`` instead.
    """
    if node.metadata.geometry_hint == "bottom":
        return True
    return node.node_type == NodeType.GATEWAY
```

In `_compute_size`, replace:

```python
        regular = [c for c in node.children if c.node_type != NodeType.GATEWAY]
        gateways = [c for c in node.children if c.node_type == NodeType.GATEWAY]
```

with:

```python
        regular = [c for c in node.children if not _is_bottom_hinted(c)]
        gateways = [c for c in node.children if _is_bottom_hinted(c)]
```

Apply the identical change in `_place_children` (the second occurrence of the same partition).

- [ ] **Step 6: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/contracts/test_topology.py tests/unit/layout/test_adaptive_algorithm.py -v`
Expected: PASS — hint-driven placement works; legacy gateways still bottom-row.

- [ ] **Step 7: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add src/zabbix_automap/contracts/topology.py src/zabbix_automap/topology/rules/initial_placement.py src/zabbix_automap/layout/adaptive.py tests/unit/contracts/test_topology.py tests/unit/layout/test_adaptive_algorithm.py
git commit -m "$(cat <<'EOF'
feat(layout): geometry_hint on NodeMetadata controls bottom placement (L5)

Layout reads geometry_hint='bottom' to place a child at the bottom of its parent. Gateways now stamp the hint via initial_placement; legacy NodeType.GATEWAY check kept as a safety fallback.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task E.6 — Font metrics via `RendererCapabilities`

**Files:**
- Modify: `src/zabbix_automap/contracts/render.py:48-56` (add font fields to `RendererCapabilities`)
- Modify: `src/zabbix_automap/layout/adaptive.py:27-32` (read caps in `compute`/`_leaf_cell_width`)
- Modify: `src/zabbix_automap/renderers/zabbix_sysmap.py:333-341` (populate fields)
- Modify: `tests/unit/layout/test_adaptive_algorithm.py` (test caps drive width)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/contracts/test_render.py`:

```python
class TestRendererCapabilitiesFontMetrics:
    def test_font_fields_have_documented_defaults(self) -> None:
        from zabbix_automap.contracts.render import RendererCapabilities

        caps = RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
        )
        assert caps.font_char_px == 5
        assert caps.label_below_icon_px == 36
        assert caps.container_label_px == 20
```

Append to `tests/unit/layout/test_adaptive_algorithm.py`:

```python
class TestFontMetricsFromCaps:
    def test_doubling_font_char_px_doubles_label_width(self) -> None:
        """Doubling caps.font_char_px must roughly double the leaf cell
        width when the label is the dominant dimension."""
        from zabbix_automap.contracts import (
            HierarchyNode,
            NodeType,
            RendererCapabilities,
            TopologyTree,
        )
        from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm

        long_label = "a" * 50  # forces label-width > host_size
        leaf = HierarchyNode(id="l", label=long_label, node_type=NodeType.HOST)
        root = HierarchyNode(
            id="root", label="r", node_type=NodeType.CONTAINER, children=[leaf]
        )
        layout = AdaptiveLayoutAlgorithm(host_size=24, auto_size=True)

        caps_5 = RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
            font_char_px=5,
        )
        layout.compute(TopologyTree(root=root), capabilities=caps_5)
        w_5 = leaf.geometry.width

        # Build a fresh tree (geometry is mutated in place).
        leaf2 = HierarchyNode(id="l", label=long_label, node_type=NodeType.HOST)
        root2 = HierarchyNode(
            id="root", label="r", node_type=NodeType.CONTAINER, children=[leaf2]
        )
        caps_10 = RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
            font_char_px=10,
        )
        layout.compute(TopologyTree(root=root2), capabilities=caps_10)
        w_10 = leaf2.geometry.width

        assert w_10 > w_5
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/contracts/test_render.py::TestRendererCapabilitiesFontMetrics tests/unit/layout/test_adaptive_algorithm.py::TestFontMetricsFromCaps -v`
Expected: FAIL — `RendererCapabilities` rejects `font_char_px`.

- [ ] **Step 3: Add font fields to `RendererCapabilities`**

In `src/zabbix_automap/contracts/render.py`, replace `RendererCapabilities` with:

```python
@dataclass(frozen=True)
class RendererCapabilities:
    supports_nested_maps: bool
    supports_link_labels: bool
    supports_macros_in_labels: bool
    max_elements_per_map: int | None
    supports_dynamic_metrics: bool
    supports_explicit_layout: bool
    font_char_px: int = 5
    label_below_icon_px: int = 36
    container_label_px: int = 20
```

- [ ] **Step 4: Read caps in `AdaptiveLayoutAlgorithm.compute`**

In `src/zabbix_automap/layout/adaptive.py`, remove the module-level constants `_CHAR_PX` and `_LABEL_BELOW_ICON_PX`. Add an instance-level pair populated at the top of `compute`:

```python
    def compute(self, tree: TopologyTree, capabilities: RendererCapabilities) -> LayoutResult:
        self._caps_font_char_px = capabilities.font_char_px
        self._caps_label_below_icon_px = capabilities.label_below_icon_px
        self._caps_container_label_px = capabilities.container_label_px
        self._leaf_cell_cache = {}
        if self._auto_size:
            return self._compute_auto_size(tree)
        return self._compute_fixed_canvas(tree)
```

Update `_leaf_cell_width` to read `self._caps_font_char_px`:

```python
    def _leaf_cell_width(self, node: ContractsHierarchyNode, host_size: int) -> int:
        cache_key = (host_size, node.id)
        cached = self._leaf_cell_cache.get(cache_key)
        if cached is not None:
            return cached
        lines = node.label.split("\n")
        label_w = max(len(line) * self._caps_font_char_px for line in lines)
        result = max(host_size, label_w)
        self._leaf_cell_cache[cache_key] = result
        return result
```

Replace every reference to `_LABEL_BELOW_ICON_PX` in `_compute_size` and `_place_children` with `self._caps_label_below_icon_px`.

- [ ] **Step 5: Populate the new fields in `ZabbixSysmapRenderer.capabilities()`**

Replace `capabilities` (lines 333-341) with:

```python
    def capabilities(self) -> RendererCapabilities:
        return RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
            font_char_px=5,
            label_below_icon_px=36,
            container_label_px=20,
        )
```

(Note: `supports_nested_maps` flips to `False` because Phase G4 documents that no rule produces nested maps. We change it here in E6 too — earlier, layout assumed it; renderer Phase G4 finalises the cleanup.)

- [ ] **Step 6: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/contracts/test_render.py tests/unit/layout/test_adaptive_algorithm.py tests/unit/renderers/test_zabbix_sysmap.py -v`
Expected: PASS — fields default; layout reads them; renderer publishes them.

- [ ] **Step 7: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add src/zabbix_automap/contracts/render.py src/zabbix_automap/layout/adaptive.py src/zabbix_automap/renderers/zabbix_sysmap.py tests/unit/contracts/test_render.py tests/unit/layout/test_adaptive_algorithm.py
git commit -m "$(cat <<'EOF'
feat(layout): font metrics flow through RendererCapabilities (L6)

Layout reads font_char_px / label_below_icon_px / container_label_px from RendererCapabilities. Module-level constants removed. Zabbix renderer publishes the same values it used hard-coded.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task E.7 — Property tests for nested containers

**Files:**
- Modify: `tests/unit/layout/test_adaptive_algorithm.py` (add Hypothesis property tests)

- [ ] **Step 1: Write the property tests**

Append to `tests/unit/layout/test_adaptive_algorithm.py`:

```python
import string

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st


def _label() -> st.SearchStrategy[str]:
    return st.text(
        alphabet=string.ascii_letters + string.digits + "-_",
        min_size=1,
        max_size=8,
    )


def _leaf_node() -> st.SearchStrategy:
    from zabbix_automap.contracts import HierarchyNode, NodeType

    return _label().map(
        lambda s: HierarchyNode(id=f"h:{s}", label=s, node_type=NodeType.HOST)
    )


def _container_node(depth: int) -> st.SearchStrategy:
    from zabbix_automap.contracts import HierarchyNode, NodeType

    if depth == 0:
        children_strategy = st.lists(_leaf_node(), min_size=1, max_size=4)
    else:
        children_strategy = st.lists(
            st.one_of(_leaf_node(), _container_node(depth - 1)),
            min_size=1,
            max_size=3,
        )
    return st.tuples(_label(), children_strategy).map(
        lambda t: HierarchyNode(
            id=f"c:{t[0]}",
            label=t[0],
            node_type=NodeType.CONTAINER,
            children=t[1],
        )
    )


def _walk_nodes(node):
    yield node
    for child in node.children:
        yield from _walk_nodes(child)


def _stable_id(node) -> str:
    """Hypothesis-generated trees may produce duplicate ids; the layout
    indexes by id, so this helper normalises ids to be unique."""
    counter = [0]

    def _walk(n):
        counter[0] += 1
        n.id = f"{n.id}#{counter[0]}"
        for child in n.children:
            _walk(child)

    _walk(node)
    return node.id


@settings(max_examples=15, deadline=None)
@given(_container_node(depth=3))
def test_layout_no_overlap_among_leaves(root):
    from zabbix_automap.contracts import (
        NodeType,
        RendererCapabilities,
        TopologyTree,
    )
    from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm

    _stable_id(root)
    layout = AdaptiveLayoutAlgorithm(host_size=24, auto_size=True)
    caps = RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=500,
        supports_dynamic_metrics=True,
        supports_explicit_layout=True,
    )
    layout.compute(TopologyTree(root=root), capabilities=caps)

    leaves = [
        n
        for n in _walk_nodes(root)
        if n.node_type == NodeType.HOST and n.geometry is not None
    ]
    for i, a in enumerate(leaves):
        for b in leaves[i + 1 :]:
            assert not _rects_overlap(a.geometry, b.geometry), (a.id, b.id)


@settings(max_examples=15, deadline=None)
@given(_container_node(depth=3))
def test_layout_children_inside_parent(root):
    from zabbix_automap.contracts import RendererCapabilities, TopologyTree
    from zabbix_automap.layout.adaptive import AdaptiveLayoutAlgorithm

    _stable_id(root)
    layout = AdaptiveLayoutAlgorithm(host_size=24, auto_size=True)
    caps = RendererCapabilities(
        supports_nested_maps=False,
        supports_link_labels=True,
        supports_macros_in_labels=True,
        max_elements_per_map=500,
        supports_dynamic_metrics=True,
        supports_explicit_layout=True,
    )
    layout.compute(TopologyTree(root=root), capabilities=caps)

    def _check(parent):
        if parent.geometry is None:
            return
        for child in parent.children:
            if child.geometry is None:
                continue
            assert child.geometry.x >= parent.geometry.x
            assert child.geometry.y >= parent.geometry.y
            assert (
                child.geometry.x + child.geometry.width
                <= parent.geometry.x + parent.geometry.width
            )
            assert (
                child.geometry.y + child.geometry.height
                <= parent.geometry.y + parent.geometry.height
            )
            _check(child)

    _check(root)


def _rects_overlap(a, b) -> bool:
    return not (
        a.x + a.width <= b.x
        or b.x + b.width <= a.x
        or a.y + a.height <= b.y
        or b.y + b.height <= a.y
    )
```

- [ ] **Step 2: Run property tests**

Run: `.venv/bin/pytest tests/unit/layout/test_adaptive_algorithm.py -v -k "no_overlap or inside_parent"`
Expected: PASS — properties hold across the generated trees. If any tree shrinks to a counter-example, fix the underlying layout regression before continuing.

- [ ] **Step 3: Run full QA gate**

Run: `scripts/qa.sh`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add tests/unit/layout/test_adaptive_algorithm.py
git commit -m "$(cat <<'EOF'
test(layout): Hypothesis property tests for nested containers (L7)

Properties: no overlap among any pair of leaves, every node geometry inside its parent's geometry. Generates 3-level trees.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

**Phase E done when:**
- [ ] L1 (REFERENCE leaf) — E1 closed.
- [ ] L3 (per-row max) — E2 closed.
- [ ] L2 (memo) — E3 closed.
- [ ] L4 (padding per depth) — E4 closed.
- [ ] L5 (geometry_hint) — E5 closed.
- [ ] L6 (caps font metrics) — E6 closed.
- [ ] L7 (property tests) — E7 closed.
- [ ] `scripts/qa.sh` exits 0.

---

## Phase F — Render policy cleanup

**Orientation.** Phase F consumes A4 (structured `LinkVisual` + `metric_template`). F1 finishes the work A4 set up — `RenderPolicy` now emits structured visuals; renderers materialise the metric placeholders. F2 makes `render_label` coerce `None`/`""` to empty strings so `${ip}` in templates does not leak literal `"None"`. F3 deletes a dead `if visual is None: continue` branch the renderer carried while we were transitioning.

### Task F.1 — Structured `LinkVisual` flow end-to-end

**Files:**
- Modify: `src/zabbix_automap/render_policy/policy.py:111-142` (rewrite `_link_visual` and drop `{?last(...)}` from `_link_context`)
- Modify: `src/zabbix_automap/render_policy/defaults.py:74-89` (set `metric_template="${in}\n${out}"` on the LINK_LINE rule)
- Modify: `src/zabbix_automap/renderers/zabbix_sysmap.py:267-273` (substitute metric placeholders in `_link_payload`)
- Modify: `tests/unit/render_policy/test_policy.py` (assert structured fields)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/render_policy/test_policy.py`:

```python
class TestStructuredLinkVisual:
    def test_link_visual_carries_metrics_and_template(self) -> None:
        """LinkVisual returned by RenderPolicy carries in_metric, out_metric,
        and metric_template — backend-specific macro substitution is the
        renderer's job."""
        from zabbix_automap.config.render_policy import (
            LinkRule,
            LinkVisualSpec,
            RenderPolicyConfig,
        )
        from zabbix_automap.contracts import (
            HierarchyNode,
            ItemRef,
            LabelPlacement,
            NodeType,
            RendererCapabilities,
            TopologyLink,
        )
        from zabbix_automap.render_policy.policy import RenderPolicy

        config = RenderPolicyConfig(
            link_rules=[
                LinkRule(
                    name="speed_link",
                    match_label_placement=LabelPlacement.LINK_LINE,
                    visual=LinkVisualSpec(
                        label_template="",
                        style="solid",
                        metric_template="${in}\n${out}",
                    ),
                )
            ]
        )
        caps = RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
        )
        policy = RenderPolicy(config, capabilities=caps)
        in_ref = ItemRef(item_id="1", technical_host="h1", key="net.if.in[eth0]")
        out_ref = ItemRef(item_id="2", technical_host="h1", key="net.if.out[eth0]")
        link = TopologyLink(
            source_id="a",
            target_id="b",
            lca_node_id="root",
            in_metric=in_ref,
            out_metric=out_ref,
            label_placement=LabelPlacement.LINK_LINE,
        )
        src = HierarchyNode(id="a", label="a", node_type=NodeType.HOST)
        tgt = HierarchyNode(id="b", label="b", node_type=NodeType.HOST)
        visual = policy._link_visual(link, src, tgt)
        assert visual.in_metric == in_ref
        assert visual.out_metric == out_ref
        assert visual.metric_template == "${in}\n${out}"
        # The label_text is still rendered from label_template (empty here).
        assert visual.label_text == ""

    def test_link_visual_without_metrics_has_empty_template(self) -> None:
        from zabbix_automap.config.render_policy import RenderPolicyConfig
        from zabbix_automap.contracts import (
            HierarchyNode,
            LabelPlacement,
            NodeType,
            RendererCapabilities,
            TopologyLink,
        )
        from zabbix_automap.render_policy.policy import RenderPolicy

        caps = RendererCapabilities(
            supports_nested_maps=False,
            supports_link_labels=True,
            supports_macros_in_labels=True,
            max_elements_per_map=500,
            supports_dynamic_metrics=True,
            supports_explicit_layout=True,
        )
        policy = RenderPolicy(RenderPolicyConfig(), capabilities=caps)
        link = TopologyLink(
            source_id="a",
            target_id="b",
            lca_node_id="root",
            in_metric=None,
            out_metric=None,
            label_placement=LabelPlacement.NONE,
        )
        src = HierarchyNode(id="a", label="a", node_type=NodeType.HOST)
        tgt = HierarchyNode(id="b", label="b", node_type=NodeType.HOST)
        visual = policy._link_visual(link, src, tgt)
        assert visual.in_metric is None
        assert visual.out_metric is None
        assert visual.metric_template == ""
```

Append to `tests/unit/renderers/test_zabbix_sysmap.py` (or create the test if it does not exist):

```python
class TestRenderLinkLabel:
    def test_metric_template_substitutes_zabbix_macros(self) -> None:
        from zabbix_automap.contracts import ItemRef
        from zabbix_automap.contracts.render import LinkVisual
        from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

        in_ref = ItemRef(item_id="1", technical_host="h1", key="net.if.in[eth0]")
        out_ref = ItemRef(item_id="2", technical_host="h1", key="net.if.out[eth0]")
        visual = LinkVisual(
            label_text="",
            style="solid",
            in_metric=in_ref,
            out_metric=out_ref,
            metric_template="${in}\n${out}",
        )
        label = ZabbixSysmapRenderer._link_label(visual)
        assert "{?last(/h1/net.if.in[eth0])}" in label
        assert "{?last(/h1/net.if.out[eth0])}" in label
        assert "\n" in label

    def test_literal_label_when_no_metric_template(self) -> None:
        from zabbix_automap.contracts.render import LinkVisual
        from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

        visual = LinkVisual(label_text="my label", style="solid")
        assert ZabbixSysmapRenderer._link_label(visual) == "my label"

    def test_metric_template_with_only_in_metric(self) -> None:
        from zabbix_automap.contracts import ItemRef
        from zabbix_automap.contracts.render import LinkVisual
        from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

        in_ref = ItemRef(item_id="1", technical_host="h1", key="net.if.in[eth0]")
        visual = LinkVisual(
            label_text="",
            style="solid",
            in_metric=in_ref,
            out_metric=None,
            metric_template="${in}\n${out}",
        )
        label = ZabbixSysmapRenderer._link_label(visual)
        assert "{?last(/h1/net.if.in[eth0])}" in label
        # ${out} substitutes to empty string when out_metric is None.
        assert "{?last(/h1/net.if.in[eth0])}\n" in label
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/render_policy/test_policy.py::TestStructuredLinkVisual tests/unit/renderers/test_zabbix_sysmap.py::TestRenderLinkLabel -v`
Expected: FAIL — `_link_visual` does not yet populate the structured fields; `_link_label` does not exist.

- [ ] **Step 3: Rewrite `RenderPolicy._link_visual` and drop the macro builder from `_link_context`**

In `src/zabbix_automap/render_policy/policy.py`, replace `_link_visual` and `_link_context` (lines 111-142) with:

```python
    def _link_visual(
        self,
        link: TopologyLink,
        source: HierarchyNode,
        target: HierarchyNode,
    ) -> LinkVisual:
        rule = self._find_link_rule(link, source, target)
        ctx = self._link_context(link, source, target)

        if rule is not None:
            return LinkVisual(
                label_text=render_label(rule.visual.label_template, ctx),
                style=rule.visual.style,
                in_metric=link.in_metric,
                out_metric=link.out_metric,
                metric_template=rule.visual.metric_template,
            )
        return LinkVisual(
            label_text="",
            style="solid",
            in_metric=link.in_metric,
            out_metric=link.out_metric,
            metric_template="",
        )

    def _link_context(
        self,
        link: TopologyLink,
        source: HierarchyNode,
        target: HierarchyNode,
    ) -> dict[str, str]:
        del link  # link metadata flows via structured fields, not the template ctx
        return {
            "source_label": source.label,
            "target_label": target.label,
        }
```

- [ ] **Step 4: Update default policy to use `metric_template`**

In `src/zabbix_automap/render_policy/defaults.py`, replace the `link_rules=[...]` block (lines 74-89) with:

```python
        link_rules=[
            LinkRule(
                name="link_line_speed",
                match_label_placement=LabelPlacement.LINK_LINE,
                visual=LinkVisualSpec(
                    label_template="",
                    style="solid",
                    metric_template="${in}\n${out}",
                ),
            ),
            LinkRule(
                name="node_label_no_link_text",
                match_label_placement=LabelPlacement.NODE,
                visual=LinkVisualSpec(label_template="", style="solid"),
            ),
            LinkRule(
                name="quiet_link",
                match_label_placement=LabelPlacement.NONE,
                visual=LinkVisualSpec(label_template="", style="solid"),
            ),
        ],
```

- [ ] **Step 5: Add `_link_label` to `ZabbixSysmapRenderer` and use it in `_link_payload`**

In `src/zabbix_automap/renderers/zabbix_sysmap.py`, add at the top:

```python
import string
```

Replace `_link_payload` (lines 267-273) with:

```python
    @staticmethod
    def _link_payload(src: str, tgt: str, visual: LinkVisual) -> dict[str, Any]:
        return {
            "selementid1": src,
            "selementid2": tgt,
            "label": ZabbixSysmapRenderer._link_label(visual),
        }

    @staticmethod
    def _link_label(visual: LinkVisual) -> str:
        if visual.metric_template:
            in_macro = (
                f"{{?last(/{visual.in_metric.technical_host}/{visual.in_metric.key})}}"
                if visual.in_metric is not None
                else ""
            )
            out_macro = (
                f"{{?last(/{visual.out_metric.technical_host}/{visual.out_metric.key})}}"
                if visual.out_metric is not None
                else ""
            )
            return string.Template(visual.metric_template).safe_substitute(
                in=in_macro, out=out_macro
            )
        return visual.label_text
```

- [ ] **Step 6: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/render_policy/ tests/unit/renderers/ -v`
Expected: PASS — structured fields surfaced; renderer materialises Zabbix macros via the template.

- [ ] **Step 7: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add src/zabbix_automap/render_policy/policy.py src/zabbix_automap/render_policy/defaults.py src/zabbix_automap/renderers/zabbix_sysmap.py tests/unit/render_policy/test_policy.py tests/unit/renderers/test_zabbix_sysmap.py
git commit -m "$(cat <<'EOF'
refactor(render): structured LinkVisual flows end-to-end (R1)

RenderPolicy emits structured LinkVisual carrying in_metric/out_metric/metric_template. ZabbixSysmapRenderer materialises {?last(...)} macros via _link_label. Backend-specific syntax now lives only in the renderer.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task F.2 — Coerce None/empty to "" in templating

**Files:**
- Modify: `src/zabbix_automap/render_policy/templating.py:14-21` (rewrite `render_label`)
- Modify: `tests/unit/render_policy/test_templating.py` (add None and empty-string cases)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/render_policy/test_templating.py`:

```python
class TestNoneCoercion:
    def test_none_value_renders_as_empty_string(self) -> None:
        from zabbix_automap.render_policy.templating import render_label

        result = render_label("${name}\n${ip}", {"name": "h1", "ip": None})
        assert result == "h1\n"

    def test_empty_string_renders_as_empty_string(self) -> None:
        from zabbix_automap.render_policy.templating import render_label

        result = render_label("${name}\n${ip}", {"name": "h1", "ip": ""})
        assert result == "h1\n"

    def test_zero_int_renders_as_zero_not_empty(self) -> None:
        """Zero is a real value; coercion only catches None and empty string."""
        from zabbix_automap.render_policy.templating import render_label

        assert render_label("count=${n}", {"n": 0}) == "count=0"

    def test_unknown_placeholder_passes_through(self) -> None:
        from zabbix_automap.render_policy.templating import render_label

        result = render_label("${name}\n${missing}", {"name": "h1"})
        assert result == "h1\n${missing}"
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/render_policy/test_templating.py::TestNoneCoercion -v`
Expected: FAIL — current `render_label` casts every value via `str()`, producing `"None"` for `None`.

- [ ] **Step 3: Rewrite `render_label`**

Replace `src/zabbix_automap/render_policy/templating.py:14-21` with:

```python
def render_label(template: str, context: dict[str, Any]) -> str:
    """Render a label template with ``${var}`` substitution.

    None and empty-string values are coerced to ``""`` so missing fields
    do not leak literal ``"None"`` into rendered labels. Unknown
    placeholders pass through unchanged.
    """
    str_context: dict[str, str] = {}
    for key, value in context.items():
        if value is None or value == "":
            str_context[key] = ""
            continue
        str_context[key] = str(value)
    return Template(template).safe_substitute(str_context)
```

- [ ] **Step 4: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/render_policy/test_templating.py -v`
Expected: PASS — None/empty coerced; zero preserved; unknown still passes through.

- [ ] **Step 5: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/render_policy/templating.py tests/unit/render_policy/test_templating.py
git commit -m "$(cat <<'EOF'
fix(render): coerce None/'' to '' in render_label (R2)

None and empty-string values produce empty placeholders instead of literal 'None'. Zero, False, and other falsy non-empty values are preserved.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task F.3 — Drop dead `visual is None` branch

**Files:**
- Modify: `src/zabbix_automap/render_policy/policy.py:40-48` (return non-None for every node except root)
- Modify: `src/zabbix_automap/renderers/zabbix_sysmap.py:140-167` (drop the `if visual is None: continue` branch)
- Modify: `tests/unit/renderers/test_zabbix_sysmap.py` (assert no skipped leaf when visual exists)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/renderers/test_zabbix_sysmap.py`:

```python
class TestNoSkippedLeaf:
    def test_every_leaf_in_plan_emits_a_selement(self, monkeypatch) -> None:
        """When RenderPolicy populates element_visuals for every non-root
        node, the renderer must emit a selement for every leaf."""
        # Build a minimal RenderPlan with two leaves and a root container.
        from zabbix_automap.contracts import (
            ElementVisual,
            Geometry,
            HierarchyNode,
            LayoutResult,
            MapDescriptor,
            NodeType,
            RenderPlan,
            TopologyTree,
        )

        leaf1 = HierarchyNode(
            id="h1",
            label="h1",
            node_type=NodeType.HOST,
            geometry=Geometry(x=0, y=0, width=24, height=24),
        )
        leaf2 = HierarchyNode(
            id="h2",
            label="h2",
            node_type=NodeType.HOST,
            geometry=Geometry(x=40, y=0, width=24, height=24),
        )
        root = HierarchyNode(
            id="root",
            label="r",
            node_type=NodeType.CONTAINER,
            children=[leaf1, leaf2],
            geometry=Geometry(x=0, y=0, width=200, height=80),
        )
        plan = RenderPlan(
            descriptor=MapDescriptor(
                name="automap-test",
                dimensions=Geometry(x=0, y=0, width=200, height=80),
                automap_marker="[automap-managed]",
            ),
            layout=LayoutResult(
                tree=TopologyTree(root=root),
                canvas=Geometry(x=0, y=0, width=200, height=80),
                icon_size=24,
                scale=1.0,
            ),
            element_visuals={
                "h1": ElementVisual(icon_id="Server", label_text="h1"),
                "h2": ElementVisual(icon_id="Server", label_text="h2"),
            },
            link_visuals={},
        )

        # Stub out the icon prefetch and zapi so the renderer constructs.
        from unittest.mock import MagicMock

        from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

        zapi = MagicMock()
        zapi.image.get.return_value = [
            {"imageid": "999", "name": "Server"},
            {"imageid": "888", "name": "Server_(24)"},
        ]
        renderer = ZabbixSysmapRenderer(zapi=zapi)
        selements, _, _ = renderer._build_payload(plan)
        assert len(selements) == 2
```

- [ ] **Step 2: Run test, expect fail**

The test may pass already if every leaf has an `ElementVisual` in `element_visuals`. The point of this task is to delete the dead branch and replace it with a stricter contract. Add an explicit assertion in the renderer that `visual` is never None when emitting a selement.

Run: `.venv/bin/pytest tests/unit/renderers/test_zabbix_sysmap.py::TestNoSkippedLeaf -v`
Expected: PASS or FAIL depending on prefetch wiring; the next step makes the contract enforceable.

- [ ] **Step 3: Make `_element_visual` always return non-None**

Inspect `src/zabbix_automap/render_policy/policy.py` `_element_visual` (lines 78-95): it already always returns an `ElementVisual` (the falls-through branch returns `ElementVisual(icon_id=..., label_text=...)`). No change needed.

Update `build_plan` (lines 40-48) so root is the ONLY node ever skipped:

```python
        elements: dict[str, ElementVisual] = {}
        for node in nodes:
            if node.id == "root":
                continue
            elements[node.id] = self._element_visual(node)
```

(The previous code also skipped containers named `root`; the new condition collapses to a single id check, which is what the renderer expects.)

- [ ] **Step 4: Drop dead branch in `ZabbixSysmapRenderer._build_payload`**

In `src/zabbix_automap/renderers/zabbix_sysmap.py`, replace the leaf loop (lines 140-167) with:

```python
        for node in self._walk(root):
            if node.id == root.id:
                continue
            geom = node.geometry
            if geom is None:
                continue

            visual = plan.element_visuals.get(node.id)

            if node.node_type == NodeType.CONTAINER:
                shapes.append(self._container_shape(node, geom, visual, ox, oy, scale))
                continue

            # Leaf nodes always have a visual (RenderPolicy populates every
            # non-root id). If we ever see a missing one, that is a contract
            # bug — fail loud rather than silently dropping the element.
            if visual is None:
                raise RenderError(
                    f"RenderPolicy did not populate visual for leaf {node.id!r}"
                )

            next_id += 1
            selementid = str(next_id)
            node_to_selementid[node.id] = selementid
            selements.append(
                self._leaf_selement(
                    selementid=selementid,
                    node=node,
                    geom=geom,
                    visual=visual,
                    ox=ox,
                    oy=oy,
                    scale=scale,
                    icon_size=icon_size,
                )
            )
```

- [ ] **Step 5: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/render_policy/ tests/unit/renderers/ -v`
Expected: PASS.

- [ ] **Step 6: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add src/zabbix_automap/render_policy/policy.py src/zabbix_automap/renderers/zabbix_sysmap.py tests/unit/renderers/test_zabbix_sysmap.py
git commit -m "$(cat <<'EOF'
refactor(render): drop visual-is-None branch (R3)

RenderPolicy populates element_visuals for every non-root id. Renderer raises RenderError if a leaf is missing a visual instead of silently skipping.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

**Phase F done when:**
- [ ] R1 (link metric structure) — F1 closed.
- [ ] R2 (None/empty coerce) — F2 closed.
- [ ] R3 (drop dead branch) — F3 closed.
- [ ] `scripts/qa.sh` exits 0.

---

## Phase G — Renderer (Zabbix sysmap)

**Orientation.** Phase G hardens the renderer adapter. G1 batches `image.get` once at construction time so per-icon-per-size fetches no longer dominate map render. G2 closes the race between `map.get` and `map.update` (a parallel cleanup can drop the map between calls). G3 strengthens cleanup safety: `marker AND name-prefix` (today is `OR`). G4 removes `SELEM_MAP` and `supports_nested_maps=True` because no rule ever produces nested maps. G5 is documentation-only — uplink healthstate via external probe.

### Task G.1 — Image prefetch in `__init__`

**Files:**
- Modify: `src/zabbix_automap/renderers/zabbix_sysmap.py:60-72` (prefetch images)
- Modify: `src/zabbix_automap/renderers/zabbix_sysmap.py:275-305` (`_resolve_icon` becomes pure dict lookup)
- Modify: `tests/unit/renderers/test_zabbix_sysmap.py` (assert prefetch happens once)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/renderers/test_zabbix_sysmap.py`:

```python
class TestImagePrefetch:
    def test_prefetch_runs_once_at_init(self) -> None:
        from unittest.mock import MagicMock

        from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

        zapi = MagicMock()
        zapi.image.get.return_value = [
            {"imageid": "100", "name": "Server"},
            {"imageid": "101", "name": "Server_(48)"},
            {"imageid": "200", "name": "Router"},
        ]
        renderer = ZabbixSysmapRenderer(zapi=zapi)
        assert zapi.image.get.call_count == 1
        # Subsequent _resolve_icon calls do not re-hit the API.
        renderer._resolve_icon("Server", 48)
        renderer._resolve_icon("Router", 48)
        renderer._resolve_icon("Server", 48)
        assert zapi.image.get.call_count == 1

    def test_resolve_icon_uses_size_specific_then_bare_then_fallback(self) -> None:
        from unittest.mock import MagicMock

        from zabbix_automap.renderers.zabbix_sysmap import (
            _ICON_FALLBACK_IMAGEID,
            ZabbixSysmapRenderer,
        )

        zapi = MagicMock()
        zapi.image.get.return_value = [
            {"imageid": "1", "name": "Server"},
            {"imageid": "2", "name": "Server_(48)"},
            {"imageid": "3", "name": "Router_(24)"},
        ]
        renderer = ZabbixSysmapRenderer(zapi=zapi)
        assert renderer._resolve_icon("Server", 48) == "2"  # sized form
        assert renderer._resolve_icon("Server", 24) == "1"  # bare form (no _(24))
        assert renderer._resolve_icon("Missing", 48) == _ICON_FALLBACK_IMAGEID
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/renderers/test_zabbix_sysmap.py::TestImagePrefetch -v`
Expected: FAIL — `_resolve_icon` calls `image.get` per cache miss.

- [ ] **Step 3: Add `_prefetch_images` to `__init__`**

In `src/zabbix_automap/renderers/zabbix_sysmap.py`, replace `__init__` (lines 60-72) with:

```python
    def __init__(
        self,
        zapi: ZabbixAPI,
        automap_name_prefix: str = "automap-",
        automap_description_marker: str = "[automap-managed]",
    ) -> None:
        self._zapi = zapi
        self._name_prefix = automap_name_prefix
        self._marker = automap_description_marker
        self._image_index: dict[str, str] = self._prefetch_images()

    def _prefetch_images(self) -> dict[str, str]:
        """Fetch every icon image once, keyed by image name."""
        images: list[dict[str, Any]] = self._zapi.image.get(
            filter={"imagetype": 1}, output=["imageid", "name"]
        )
        return {str(img["name"]): str(img["imageid"]) for img in images}
```

- [ ] **Step 4: Rewrite `_resolve_icon` as pure dict lookup**

Replace `_resolve_icon` (lines 275-305) with:

```python
    def _resolve_icon(self, icon_name: str, size: int) -> str:
        """Return the Zabbix imageid for an icon name (cache built at init).

        Tries ``<icon_name>_(<size>)`` first, then the bare name, then a
        last-resort fallback imageid. The fallback case logs a warning so
        operators can correct the icon library.
        """
        for candidate in (f"{icon_name}_({size})", icon_name):
            imageid = self._image_index.get(candidate)
            if imageid is not None:
                return imageid

        logger.warning(
            "icon %r (size %d) not found in Zabbix; using fallback imageid %s",
            icon_name,
            size,
            _ICON_FALLBACK_IMAGEID,
        )
        return _ICON_FALLBACK_IMAGEID
```

(The `_icon_cache` instance attribute is no longer needed — drop the assignment from `__init__`.)

- [ ] **Step 5: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/renderers/test_zabbix_sysmap.py -v`
Expected: PASS — prefetch happens once; lookups are pure dict reads.

- [ ] **Step 6: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add src/zabbix_automap/renderers/zabbix_sysmap.py tests/unit/renderers/test_zabbix_sysmap.py
git commit -m "$(cat <<'EOF'
perf(renderer): prefetch image library once at construction (Z1)

Single image.get on init builds an in-memory name->imageid index. _resolve_icon becomes a pure dict lookup with the same _(size) / bare / fallback ladder.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task G.2 — Race-safe upsert

**Files:**
- Modify: `src/zabbix_automap/renderers/zabbix_sysmap.py:96-105` (handle race in `_upsert`)
- Modify: `tests/unit/renderers/test_zabbix_sysmap.py` (test race fall-through)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/renderers/test_zabbix_sysmap.py`:

```python
class TestUpsertRace:
    def test_upsert_falls_through_to_create_when_map_vanishes(self) -> None:
        from unittest.mock import MagicMock

        from zabbix_utils.exceptions import APIRequestError

        from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

        zapi = MagicMock()
        zapi.image.get.return_value = []
        zapi.map.get.return_value = [{"sysmapid": "42"}]
        zapi.map.update.side_effect = APIRequestError(
            "Map with the given ID not found"
        )
        zapi.map.create.return_value = {"sysmapids": ["43"]}
        renderer = ZabbixSysmapRenderer(zapi=zapi)
        result = renderer._upsert("automap-test", {"name": "automap-test"})
        assert result == "43"
        zapi.map.create.assert_called_once()

    def test_upsert_propagates_unrelated_errors(self) -> None:
        from unittest.mock import MagicMock

        from zabbix_utils.exceptions import APIRequestError

        from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

        zapi = MagicMock()
        zapi.image.get.return_value = []
        zapi.map.get.return_value = [{"sysmapid": "42"}]
        zapi.map.update.side_effect = APIRequestError("invalid params")
        renderer = ZabbixSysmapRenderer(zapi=zapi)
        try:
            renderer._upsert("automap-test", {"name": "automap-test"})
        except APIRequestError as exc:
            assert "invalid params" in str(exc)
            return
        raise AssertionError("APIRequestError should have propagated")
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/renderers/test_zabbix_sysmap.py::TestUpsertRace -v`
Expected: FAIL — `_upsert` re-raises every `APIRequestError`.

- [ ] **Step 3: Implement race fall-through in `_upsert`**

Replace `_upsert` (lines 96-105) with:

```python
    def _upsert(self, name: str, payload: dict[str, Any]) -> str:
        existing: list[dict[str, Any]] = self._zapi.map.get(
            filter={"name": name}, output=["sysmapid"]
        )
        if existing:
            sysmap_id = str(existing[0]["sysmapid"])
            try:
                self._zapi.map.update({"sysmapid": sysmap_id, **payload})
                return sysmap_id
            except (APIRequestError, ProcessingError) as exc:
                msg = str(exc).lower()
                if "not found" in msg or "no permissions" in msg:
                    # Map vanished between get and update — fall through to create.
                    pass
                else:
                    raise
        result = self._zapi.map.create(payload)
        return str(result["sysmapids"][0])
```

- [ ] **Step 4: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/renderers/test_zabbix_sysmap.py -v -k "Upsert"`
Expected: PASS — race falls through; unrelated errors propagate.

- [ ] **Step 5: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/renderers/zabbix_sysmap.py tests/unit/renderers/test_zabbix_sysmap.py
git commit -m "$(cat <<'EOF'
fix(renderer): race-safe upsert (Z2)

If map.update fails because the map vanished between get and update (cleanup running in parallel), fall through to map.create instead of crashing.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task G.3 — Cleanup: name AND marker

**Files:**
- Modify: `src/zabbix_automap/renderers/zabbix_sysmap.py:311-331` (`cleanup` requires both)
- Modify: `tests/unit/renderers/test_zabbix_sysmap.py` (renamed maps no longer cleaned up)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/renderers/test_zabbix_sysmap.py`:

```python
class TestCleanupAndCondition:
    def test_renamed_map_no_longer_eligible(self) -> None:
        """A map carrying the marker but renamed away from the prefix is
        skipped. Operators who rename automap maps lose cleanup eligibility
        until they fix the name."""
        from unittest.mock import MagicMock

        from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

        zapi = MagicMock()
        zapi.image.get.return_value = []
        zapi.map.get.return_value = [
            {
                "sysmapid": "1",
                "name": "automap-A",
                "description": "[automap-managed]",
            },
            {
                "sysmapid": "2",
                "name": "renamed-by-operator",
                "description": "[automap-managed]",
            },
            {
                "sysmapid": "3",
                "name": "automap-no-marker",
                "description": "",
            },
        ]
        renderer = ZabbixSysmapRenderer(zapi=zapi)
        report = renderer.cleanup("[automap-managed]")
        assert report.removed_maps == ["automap-A"]

    def test_neither_match_is_skipped(self) -> None:
        from unittest.mock import MagicMock

        from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

        zapi = MagicMock()
        zapi.image.get.return_value = []
        zapi.map.get.return_value = [
            {"sysmapid": "1", "name": "user-map", "description": ""},
        ]
        renderer = ZabbixSysmapRenderer(zapi=zapi)
        report = renderer.cleanup("[automap-managed]")
        assert report.removed_maps == []
        zapi.map.delete.assert_not_called()
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/renderers/test_zabbix_sysmap.py::TestCleanupAndCondition -v`
Expected: FAIL — current `cleanup` uses `OR`, deletes both `automap-A` and `renamed-by-operator`.

- [ ] **Step 3: Tighten cleanup to AND**

Replace the loop in `cleanup` (lines 318-331) with:

```python
        for m in all_maps:
            name = str(m.get("name", ""))
            description = str(m.get("description", ""))
            if not (name.startswith(self._name_prefix) and marker in description):
                continue
            try:
                self._zapi.map.delete(str(m["sysmapid"]))
                removed.append(name)
            except (APIRequestError, ProcessingError) as exc:
                errors.append(f"{name}: {exc}")
                skipped.append(name)
```

Also update the `cleanup` docstring:

```python
    def cleanup(self, marker: str) -> CleanupReport:
        """Delete maps whose name AND description both signal automap ownership.

        Both conditions must hold: name starts with the configured prefix
        (default ``"automap-"``) AND description contains ``marker``. Operators
        who rename automap-managed maps lose cleanup eligibility — they must
        either keep the prefix or accept manual cleanup.
        """
```

- [ ] **Step 4: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/renderers/test_zabbix_sysmap.py -v -k "Cleanup"`
Expected: PASS.

- [ ] **Step 5: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/renderers/zabbix_sysmap.py tests/unit/renderers/test_zabbix_sysmap.py
git commit -m "$(cat <<'EOF'
fix(renderer): cleanup requires name prefix AND marker (Z3)

Operators who rename automap maps lose cleanup eligibility. Both conditions must hold to delete; documented in the cleanup docstring.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task G.4 — Drop unused `SELEM_MAP` / `supports_nested_maps`

**Files:**
- Modify: `src/zabbix_automap/renderers/zabbix_sysmap.py:42` (remove `SELEM_MAP`)
- Modify: `src/zabbix_automap/renderers/zabbix_sysmap.py:333-341` (already done in E6 — verify `supports_nested_maps=False`)
- Modify: `tests/unit/renderers/test_zabbix_sysmap.py` (assert capability is False)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/renderers/test_zabbix_sysmap.py`:

```python
class TestNoNestedMaps:
    def test_capabilities_says_no_nested_maps(self) -> None:
        from unittest.mock import MagicMock

        from zabbix_automap.renderers.zabbix_sysmap import ZabbixSysmapRenderer

        zapi = MagicMock()
        zapi.image.get.return_value = []
        renderer = ZabbixSysmapRenderer(zapi=zapi)
        caps = renderer.capabilities()
        assert caps.supports_nested_maps is False

    def test_selem_map_constant_removed(self) -> None:
        from zabbix_automap.renderers import zabbix_sysmap

        assert not hasattr(zabbix_sysmap, "SELEM_MAP")
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/renderers/test_zabbix_sysmap.py::TestNoNestedMaps -v`
Expected: FAIL — `SELEM_MAP` exists; capabilities-related test was set up in E6 but `SELEM_MAP` constant remains.

- [ ] **Step 3: Remove `SELEM_MAP`**

In `src/zabbix_automap/renderers/zabbix_sysmap.py`, remove line 42 (`SELEM_MAP = 1`). The remaining constants `SELEM_HOST` and `SELEM_IMAGE` are still in use.

- [ ] **Step 4: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/renderers/test_zabbix_sysmap.py -v`
Expected: PASS.

- [ ] **Step 5: Run full check**

Run: `scripts/check.sh`
Expected: PASS — vulture should now see no unused symbol.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/renderers/zabbix_sysmap.py tests/unit/renderers/test_zabbix_sysmap.py
git commit -m "$(cat <<'EOF'
chore(renderer): drop unused SELEM_MAP and nested-maps support (Z4)

No rule produces nested maps. Drop the SELEM_MAP=1 constant; supports_nested_maps already flipped to False in E6.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task G.5 — Document uplink healthstate in architecture.md

**Files:**
- Modify: `docs/architecture.md` (append "Known limitations" section)

- [ ] **Step 1: Append the documentation**

Append to `docs/architecture.md`:

```markdown
## Known limitations

### LOCALNET / INTERNET healthstate

LOCALNET and INTERNET nodes render as `SELEM_IMAGE` with no associated host.
Therefore Zabbix has no host status it can drive an associated colour from —
the cloud icon stays neutral regardless of upstream health.

To monitor uplink degradation, deploy an external probe host (for example
`internet-probe-<site>`) and wire it as a `NodeType.HOST` adjacent to the
cloud. The probe's status drives the visible colour, and a topology rule can
position the probe right next to the cloud so the visual story is unambiguous.

A future spec may introduce `NodeType.UPLINK_PROBE` to formalise this
pattern. Until then, operators handle it via the standard
`role: probe` + `extras.uplink_for: <cloud-id>` convention.
```

- [ ] **Step 2: Verify docs**

Run: `grep -nE "TBD|TODO|FIXME" docs/architecture.md`
Expected: no matches.

- [ ] **Step 3: Commit**

```bash
git add docs/architecture.md
git commit -m "$(cat <<'EOF'
docs(architecture): document LOCALNET/INTERNET healthstate workaround (Z5)

Operators wire an external probe host adjacent to the cloud; probe's status drives the visible colour. Code change deferred (NodeType.UPLINK_PROBE) — tracked separately.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

**Phase G done when:**
- [ ] Z1 (image prefetch) — G1 closed.
- [ ] Z2 (race-safe upsert) — G2 closed.
- [ ] Z3 (cleanup AND) — G3 closed.
- [ ] Z4 (SELEM_MAP cleanup) — G4 closed.
- [ ] Z5 (uplink healthstate) — G5 documented (deferred).
- [ ] `scripts/qa.sh` exits 0.

---

## Phase H — Enrichment

**Orientation.** Phase H removes one specialised resolver (`PeerResolver`) by routing peers through the same `FieldResolver(multi=True)` machinery that already handles `clients`. H1 changes `EnrichedHost.peers` from `list[ResolvedField[str]]` to `ResolvedField[frozenset[str]]` and updates the one rule that iterates peers. H2 logs a warning when a value fails coercion (today silently returns None). H3 introduces a `ResolvedExtras` helper for type-narrowed access, used by `internet.clouds` to clean up the `isinstance(val, str)` boilerplate.

### Task H.1 — Unify peer resolution via `FieldResolver`

**Files:**
- Modify: `src/zabbix_automap/contracts/enriched.py:39` (peers becomes `ResolvedField[frozenset[str]]`)
- Modify: `src/zabbix_automap/enrichment/pipeline.py` (drop `peer_resolver`, add `peers_resolver`)
- Delete: `src/zabbix_automap/enrichment/peers.py`
- Modify: `src/zabbix_automap/pipeline.py:233-271` (build `peers_resolver` from `cfg.peer_macros`/`peer_inventory_field`)
- Modify: `src/zabbix_automap/pipeline.py:44-45` (drop import of PeerResolver)
- Modify: `src/zabbix_automap/topology/rules/internet_peer_links.py:63-67` (iterate `host.peers.value`)
- Modify: `tests/unit/enrichment/test_pipeline.py` (use `peers_resolver` shape)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/enrichment/test_pipeline.py`:

```python
class TestPeersAsFrozenset:
    def test_peers_is_resolved_field_of_frozenset(self) -> None:
        from zabbix_automap.contracts.enriched import EnrichedHost
        from zabbix_automap.contracts.facts import RawHostFacts
        from zabbix_automap.enrichment.pipeline import EnrichmentPipeline
        from zabbix_automap.enrichment.resolver import FieldResolver
        from zabbix_automap.enrichment.sources.macro import (
            MacroConfig,
            MacroSource,
        )

        peers_resolver = FieldResolver(
            sources=[
                MacroSource(MacroConfig(macro="{$AUTOMAP_PEER}")),
                MacroSource(MacroConfig(macro="{$AUTOMAP_PEER_2}")),
            ],
            multi=True,
        )
        clients_resolver = FieldResolver(sources=[], multi=True)
        pipeline = EnrichmentPipeline(
            location_resolver=None,
            city_resolver=None,
            role_resolver=None,
            segment_resolver=None,
            clients_resolver=clients_resolver,
            networks_resolver=None,
            peers_resolver=peers_resolver,
        )
        raw = RawHostFacts(
            source="t",
            host_id="1",
            technical_name="r1",
            display_name="r1",
            macros={"{$AUTOMAP_PEER}": "r2", "{$AUTOMAP_PEER_2}": "r3"},
        )
        [enriched] = pipeline.enrich([raw])
        assert isinstance(enriched, EnrichedHost)
        assert enriched.peers.value == frozenset({"r2", "r3"})
```

- [ ] **Step 2: Run test, expect fail**

Run: `.venv/bin/pytest tests/unit/enrichment/test_pipeline.py::TestPeersAsFrozenset -v`
Expected: FAIL — `EnrichmentPipeline` rejects `peers_resolver`; `peers` is still `list[ResolvedField[str]]`.

- [ ] **Step 3: Change `EnrichedHost.peers` shape**

In `src/zabbix_automap/contracts/enriched.py`, replace lines 27-41 with:

```python
@dataclass(frozen=True)
class EnrichedHost:
    """Host with semantic fields resolved. THIS is what topology rules consume."""

    raw: RawHostFacts

    location: ResolvedField[str] | None
    city: ResolvedField[str] | None
    role: ResolvedField[str] | None
    segment: ResolvedField[str] | None
    clients: ResolvedField[frozenset[str]]
    networks: ResolvedField[list[str]]
    peers: ResolvedField[frozenset[str]]
    extras: dict[str, ResolvedField[object]] = field(default_factory=dict)
```

- [ ] **Step 4: Rewrite `EnrichmentPipeline` to use `peers_resolver`**

Replace `src/zabbix_automap/enrichment/pipeline.py` with:

```python
"""EnrichmentPipeline — orchestrates FieldResolvers per semantic field."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from zabbix_automap.contracts import EnrichedHost, RawHostFacts, ResolvedField
from zabbix_automap.enrichment.resolver import FieldResolver

logger = logging.getLogger(__name__)


@dataclass
class EnrichmentPipeline:
    """Wires FieldResolvers per known semantic field plus a flexible extras
    map for plugin-defined fields. ``peers_resolver`` is a multi=True resolver
    same as ``clients_resolver`` — peers come back as a frozenset of names.
    """

    location_resolver: FieldResolver | None
    city_resolver: FieldResolver | None
    role_resolver: FieldResolver | None
    segment_resolver: FieldResolver | None
    clients_resolver: FieldResolver  # MUST be present (multi=True)
    networks_resolver: FieldResolver | None
    peers_resolver: FieldResolver  # MUST be present (multi=True)
    extras_resolvers: dict[str, FieldResolver] = field(default_factory=dict)

    def enrich(self, raw_hosts: list[RawHostFacts]) -> list[EnrichedHost]:
        return [self._enrich_one(h) for h in raw_hosts]

    def _enrich_one(self, raw: RawHostFacts) -> EnrichedHost:
        clients_field = self.clients_resolver.resolve(raw)
        clients_typed: ResolvedField[frozenset[str]] = (
            self._coerce_to_frozenset(clients_field, host_id=raw.host_id, field_name="clients")
            if clients_field is not None
            else ResolvedField(value=frozenset(), source="default", confidence=0.0)
        )

        networks_field = (
            self.networks_resolver.resolve(raw) if self.networks_resolver else None
        )
        networks_typed: ResolvedField[list[str]] = (
            self._coerce_to_strlist(networks_field, host_id=raw.host_id, field_name="networks")
            if networks_field is not None
            else ResolvedField(value=[], source="default", confidence=0.0)
        )

        peers_field = self.peers_resolver.resolve(raw)
        peers_typed: ResolvedField[frozenset[str]] = (
            self._coerce_to_frozenset(peers_field, host_id=raw.host_id, field_name="peers")
            if peers_field is not None
            else ResolvedField(value=frozenset(), source="default", confidence=0.0)
        )

        return EnrichedHost(
            raw=raw,
            location=self._coerce_to_str(
                self.location_resolver.resolve(raw) if self.location_resolver else None,
                host_id=raw.host_id,
                field_name="location",
            ),
            city=self._coerce_to_str(
                self.city_resolver.resolve(raw) if self.city_resolver else None,
                host_id=raw.host_id,
                field_name="city",
            ),
            role=self._coerce_to_str(
                self.role_resolver.resolve(raw) if self.role_resolver else None,
                host_id=raw.host_id,
                field_name="role",
            ),
            segment=self._coerce_to_str(
                self.segment_resolver.resolve(raw) if self.segment_resolver else None,
                host_id=raw.host_id,
                field_name="segment",
            ),
            clients=clients_typed,
            networks=networks_typed,
            peers=peers_typed,
            extras={
                k: r
                for k, resolver in self.extras_resolvers.items()
                for r in [resolver.resolve(raw)]
                if r is not None
            },
        )

    @staticmethod
    def _coerce_to_str(
        rf: ResolvedField[object] | None,
        *,
        host_id: str,
        field_name: str,
    ) -> ResolvedField[str] | None:
        if rf is None:
            return None
        if not isinstance(rf.value, str):
            logger.warning(
                "host %s field %r expected str, got %s — returning None",
                host_id,
                field_name,
                type(rf.value).__name__,
            )
            return None
        return ResolvedField(
            value=rf.value, source=rf.source, confidence=rf.confidence, detail=rf.detail
        )

    @staticmethod
    def _coerce_to_frozenset(
        rf: ResolvedField[object],
        *,
        host_id: str,
        field_name: str,
    ) -> ResolvedField[frozenset[str]]:
        if isinstance(rf.value, frozenset):
            typed: frozenset[str] = frozenset(str(v) for v in rf.value)
            return ResolvedField(
                value=typed, source=rf.source, confidence=rf.confidence, detail=rf.detail
            )
        logger.warning(
            "host %s field %r expected frozenset, got %s — returning empty",
            host_id,
            field_name,
            type(rf.value).__name__,
        )
        return ResolvedField(value=frozenset(), source=rf.source, confidence=0.0)

    @staticmethod
    def _coerce_to_strlist(
        rf: ResolvedField[object],
        *,
        host_id: str,
        field_name: str,
    ) -> ResolvedField[list[str]]:
        if isinstance(rf.value, list):
            return ResolvedField(
                value=[str(x) for x in rf.value],
                source=rf.source,
                confidence=rf.confidence,
                detail=rf.detail,
            )
        logger.warning(
            "host %s field %r expected list, got %s — returning empty",
            host_id,
            field_name,
            type(rf.value).__name__,
        )
        return ResolvedField(value=[], source=rf.source, confidence=0.0)
```

- [ ] **Step 5: Delete `src/zabbix_automap/enrichment/peers.py`**

```bash
git rm src/zabbix_automap/enrichment/peers.py
```

- [ ] **Step 6: Update `Pipeline._build_enrichment_pipeline` to build `peers_resolver`**

In `src/zabbix_automap/pipeline.py`, drop the `from zabbix_automap.enrichment.peers import PeerResolver, PeerResolverConfig` import.

Replace the `peer_resolver = PeerResolver(...)` block (lines 249-254) with:

```python
        peers_resolver = self._build_peers_resolver(cfg)
```

And add the helper method beneath `_build_enrichment_pipeline`:

```python
    @staticmethod
    def _build_peers_resolver(cfg: EnrichmentConfig) -> FieldResolver:
        sources: list[MetadataSource] = []
        for macro_name in cfg.peer_macros:
            sources.append(MacroSource(MacroConfig(macro=macro_name)))
        if cfg.peer_inventory_field:
            sources.append(
                InventoryFieldSource(
                    InventoryFieldConfig(field=cfg.peer_inventory_field, format="csv")
                )
            )
        return FieldResolver(sources=sources, multi=True)
```

In the `return EnrichmentPipeline(...)` call, change `peer_resolver=peer_resolver` to `peers_resolver=peers_resolver`.

(Note: `MacroSource`/`MacroConfig`/`InventoryFieldSource`/`InventoryFieldConfig` are already imported at the top of `pipeline.py`.)

Verify the existing `InventoryFieldConfig` accepts `format="csv"`. If it does not, fall back to passing the inventory field through a tiny adapter source — copy-paste the prior CSV-splitting logic from the deleted `PeerResolver`. Inspect `src/zabbix_automap/enrichment/sources/inventory_field.py` first; if it lacks CSV semantics, add a `peers_csv` mode there as a one-line case.

- [ ] **Step 7: Update `internet.peer_links` to iterate `host.peers.value`**

In `src/zabbix_automap/topology/rules/internet_peer_links.py`, replace lines 41-46 and 63-67:

The `applies_to` block:

```python
    def applies_to(self, hosts: list[EnrichedHost]) -> bool:
        cfg = InternetPeerLinksParams()
        return any(
            h.role is not None
            and h.role.value == cfg.gateway_role
            and bool(h.peers.value)
            for h in hosts
        )
```

The `execute` peer-iteration block:

```python
            if not host.peers.value:
                continue

            self_cloud_id = f"internet:{host.raw.host_id}"
            if ctx.get_node(self_cloud_id) is None:
                continue

            for peer_name in host.peers.value:
                if peer_name == host.raw.technical_name:
                    continue
                peer = by_name.get(peer_name)
                if peer is None:
                    continue
```

- [ ] **Step 8: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/enrichment/ tests/unit/topology/rules/test_internet_peer_links.py tests/unit/test_pipeline.py -v`
Expected: PASS — peers resolver works through FieldResolver; rule iterates frozenset.

- [ ] **Step 9: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 10: Commit**

```bash
git add src/zabbix_automap/contracts/enriched.py src/zabbix_automap/enrichment/pipeline.py src/zabbix_automap/pipeline.py src/zabbix_automap/topology/rules/internet_peer_links.py tests/unit/enrichment/test_pipeline.py tests/unit/topology/rules/test_internet_peer_links.py
git rm src/zabbix_automap/enrichment/peers.py 2>/dev/null || true
git commit -m "$(cat <<'EOF'
refactor(enrichment): unify peers via FieldResolver(multi=True) (E1)

Drop the bespoke PeerResolver. peers_resolver is built from peer_macros + peer_inventory_field exactly like clients_resolver. EnrichedHost.peers becomes ResolvedField[frozenset[str]]; internet.peer_links iterates host.peers.value.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task H.2 — Coerce-failure warnings (already added in H.1)

**Files:**
- (no source changes — verify warnings logged)

H.1 already adds `logger.warning(...)` to every `_coerce_to_*` failure path. This task confirms the behaviour with a focused test.

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/enrichment/test_pipeline.py`:

```python
class TestCoerceWarnings:
    def test_coerce_to_str_logs_warning_on_non_str(self, caplog) -> None:
        import logging

        from zabbix_automap.contracts import ResolvedField
        from zabbix_automap.enrichment.pipeline import EnrichmentPipeline

        rf = ResolvedField(value=42, source="test", confidence=1.0)
        with caplog.at_level(logging.WARNING):
            result = EnrichmentPipeline._coerce_to_str(
                rf, host_id="42", field_name="role"
            )
        assert result is None
        assert any("expected str, got int" in r.message for r in caplog.records)

    def test_coerce_to_frozenset_logs_warning_on_wrong_type(
        self, caplog
    ) -> None:
        import logging

        from zabbix_automap.contracts import ResolvedField
        from zabbix_automap.enrichment.pipeline import EnrichmentPipeline

        rf = ResolvedField(value="not a frozenset", source="test", confidence=1.0)
        with caplog.at_level(logging.WARNING):
            result = EnrichmentPipeline._coerce_to_frozenset(
                rf, host_id="42", field_name="clients"
            )
        assert result.value == frozenset()
        assert any("expected frozenset" in r.message for r in caplog.records)
```

- [ ] **Step 2: Run test, expect pass (warnings already added in H.1)**

Run: `.venv/bin/pytest tests/unit/enrichment/test_pipeline.py::TestCoerceWarnings -v`
Expected: PASS — warnings emitted at the right shape.

- [ ] **Step 3: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add tests/unit/enrichment/test_pipeline.py
git commit -m "$(cat <<'EOF'
test(enrichment): cover coerce-failure warnings (E2)

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task H.3 — `ResolvedExtras` helper for typed extras access

**Files:**
- Modify: `src/zabbix_automap/contracts/enriched.py` (add `ResolvedExtras`)
- Modify: `src/zabbix_automap/topology/rules/internet_clouds.py:39-46` (use helper)
- Modify: `tests/unit/contracts/test_enriched.py` (add ResolvedExtras tests)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/contracts/test_enriched.py`:

```python
class TestResolvedExtras:
    def test_as_str_returns_string_value(self) -> None:
        from zabbix_automap.contracts import ResolvedField
        from zabbix_automap.contracts.enriched import ResolvedExtras

        extras: dict[str, ResolvedField[object]] = {
            "internet_facing": ResolvedField(
                value="true", source="tag", confidence=1.0
            )
        }
        view = ResolvedExtras(extras)
        assert view.as_str("internet_facing") == "true"
        assert view.as_str("missing") is None

    def test_as_str_returns_none_for_non_string(self) -> None:
        from zabbix_automap.contracts import ResolvedField
        from zabbix_automap.contracts.enriched import ResolvedExtras

        view = ResolvedExtras(
            {"x": ResolvedField(value=42, source="t", confidence=1.0)}
        )
        assert view.as_str("x") is None

    def test_as_int_parses_numeric_strings(self) -> None:
        from zabbix_automap.contracts import ResolvedField
        from zabbix_automap.contracts.enriched import ResolvedExtras

        view = ResolvedExtras(
            {"n": ResolvedField(value="42", source="t", confidence=1.0)}
        )
        assert view.as_int("n") == 42
        assert view.as_int("missing") is None

    def test_as_bool_handles_truthy_strings(self) -> None:
        from zabbix_automap.contracts import ResolvedField
        from zabbix_automap.contracts.enriched import ResolvedExtras

        view = ResolvedExtras(
            {
                "yes": ResolvedField(value="true", source="t", confidence=1.0),
                "no": ResolvedField(value="false", source="t", confidence=1.0),
                "garbage": ResolvedField(value="maybe", source="t", confidence=1.0),
            }
        )
        assert view.as_bool("yes") is True
        assert view.as_bool("no") is False
        assert view.as_bool("garbage") is None
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/contracts/test_enriched.py::TestResolvedExtras -v`
Expected: FAIL — `ResolvedExtras` does not exist.

- [ ] **Step 3: Add `ResolvedExtras` to `contracts/enriched.py`**

Append to `src/zabbix_automap/contracts/enriched.py`:

```python
_TRUE_STRINGS: frozenset[str] = frozenset({"true", "yes", "1", "on"})
_FALSE_STRINGS: frozenset[str] = frozenset({"false", "no", "0", "off"})


@dataclass(frozen=True)
class ResolvedExtras:
    """Type-narrowed access to ``EnrichedHost.extras``.

    ``extras`` stays ``dict[str, ResolvedField[object]]`` for plugin freedom;
    consumers that want type safety go through this view's ``as_str``,
    ``as_int``, ``as_bool`` converters. Each converter returns ``None`` if
    the key is absent or the value cannot be coerced.

    NO suppressions: ``as_int`` uses explicit ``isinstance`` branches to
    narrow ``rf.value: object`` to ``int`` or ``str`` before any conversion;
    no ``# type: ignore`` is needed.
    """

    raw: dict[str, ResolvedField[object]]

    def as_str(self, key: str) -> str | None:
        rf = self.raw.get(key)
        if rf is None or not isinstance(rf.value, str):
            return None
        return rf.value

    def as_int(self, key: str) -> int | None:
        rf = self.raw.get(key)
        if rf is None:
            return None
        value = rf.value
        if isinstance(value, int):
            return value
        if isinstance(value, str):
            try:
                return int(value)
            except ValueError:
                return None
        return None

    def as_bool(self, key: str) -> bool | None:
        rf = self.raw.get(key)
        if rf is None or not isinstance(rf.value, str):
            return None
        normalised = rf.value.lower()
        if normalised in _TRUE_STRINGS:
            return True
        if normalised in _FALSE_STRINGS:
            return False
        return None
```

- [ ] **Step 4: Use `ResolvedExtras` in `internet.clouds`**

In `src/zabbix_automap/topology/rules/internet_clouds.py`, replace `_is_internet_facing` (lines 39-46) with:

```python
def _is_internet_facing(host: EnrichedHost, cfg: InternetCloudsParams) -> bool:
    from zabbix_automap.contracts.enriched import ResolvedExtras

    val = ResolvedExtras(host.extras).as_str(cfg.internet_facing_extras_key)
    if val is None:
        return False
    return _truthy(val, cfg.internet_facing_truthy_values)
```

- [ ] **Step 5: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/contracts/test_enriched.py tests/unit/topology/rules/test_internet_clouds.py -v`
Expected: PASS.

- [ ] **Step 6: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add src/zabbix_automap/contracts/enriched.py src/zabbix_automap/topology/rules/internet_clouds.py tests/unit/contracts/test_enriched.py
git commit -m "$(cat <<'EOF'
feat(contracts): ResolvedExtras helper for typed extras access (E3)

ResolvedExtras(host.extras).as_str/.as_int/.as_bool replaces ad-hoc isinstance checks. internet.clouds uses .as_str for the internet_facing extras key.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

**Phase H done when:**
- [ ] E1 (peer resolver unify) — H1 closed.
- [ ] E2 (coerce warning) — H2 closed.
- [ ] E3 (typed extras) — H3 closed.
- [ ] `scripts/qa.sh` exits 0.

---

## Phase I — Pipeline cleanup

**Orientation.** Phase I tightens the orchestrator. I1 collapses the three near-identical `_safe_render` blocks (per-client, admin, unscoped) into one loop driven by a `_render_targets` iterator. I2 narrows the exception tuple swallowed during render so genuine programming bugs (`ValueError` from a typo, `KeyError` from a stale id) are no longer hidden behind a per-map "errors" entry.

### Task I.1 — Extract `_render_targets` iterator

**Files:**
- Modify: `src/zabbix_automap/pipeline.py:327-390` (rewrite `run` around `_render_targets`)
- Modify: `tests/unit/test_pipeline.py` (assert all three modes still produce the right maps)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/test_pipeline.py`:

```python
class TestRenderTargets:
    def test_render_targets_yields_per_client_admin_and_unscoped(self) -> None:
        from zabbix_automap.config.app import AppConfig
        from zabbix_automap.config.app import (
            OutputConfig,
            RendererConfig,
        )
        from zabbix_automap.contracts import ResolvedField
        from zabbix_automap.contracts.enriched import EnrichedHost
        from zabbix_automap.contracts.facts import RawHostFacts
        from zabbix_automap.pipeline import Pipeline

        # Build minimal config — only the fields _render_targets reads.
        cfg = AppConfig.model_validate(
            {
                "source": {"type": "zabbix"},
                "renderer": {
                    "type": "zabbix_sysmap",
                    "automap_name_prefix": "automap-",
                },
                "output": {
                    "per_client_maps": True,
                    "admin_overview": True,
                    "unscoped_map": True,
                },
            }
        )
        pipeline = Pipeline(cfg)
        # Two hosts: one tagged client=acme, one tagged client=globex.
        h1 = _enriched_host_with_clients({"acme"})        h2 = _enriched_host_with_clients({"globex"})

        targets = list(pipeline._render_targets([h1, h2]))
        labels = [t[0] for t in targets]
        assert "client=acme" in labels
        assert "client=globex" in labels
        assert "admin" in labels
        assert "unscoped" in labels
        # All four targets emitted in the right order.
        assert labels == [
            "client=acme",
            "client=globex",
            "admin",
            "unscoped",
        ]
```

(Add a `_enriched_host_with_clients` helper above the class building an `EnrichedHost` with `clients=ResolvedField(value=frozenset({...}), ...)`.)

- [ ] **Step 2: Run test, expect fail**

Run: `.venv/bin/pytest tests/unit/test_pipeline.py::TestRenderTargets -v`
Expected: FAIL — `Pipeline._render_targets` does not exist.

- [ ] **Step 3: Add `_render_targets` and rewrite `run`**

In `src/zabbix_automap/pipeline.py`, add the import:

```python
from collections.abc import Iterator
```

(Already present per the existing imports; verify.)

Add the helper directly above `run`:

```python
    def _render_targets(
        self, enriched: list[EnrichedHost]
    ) -> Iterator[tuple[str, list[EnrichedHost], str]]:
        """Yield (label, host_subset, map_name) for each configured map output."""
        prefix = self._config.renderer.automap_name_prefix
        if self._config.output.per_client_maps:
            for client in sorted(ClientScope.discover_clients(enriched)):
                yield (
                    f"client={client}",
                    ClientScope.filter_for_client(enriched, client),
                    f"{prefix}{client}",
                )
        if self._config.output.admin_overview:
            yield "admin", enriched, f"{prefix}admin-overview"
        if self._config.output.unscoped_map:
            yield "unscoped", enriched, f"{prefix}global"
```

Replace `run` (lines 327-390) with:

```python
    def run(self) -> PipelineRunReport:
        """Fetch hosts, enrich, render every configured map.

        Returns a ``PipelineRunReport`` with one entry in ``rendered`` per
        successful map and one entry in ``errors`` per per-map failure
        (renderer raised an expected exception). Construction failures
        (unknown rule, missing API client) propagate.
        """
        source = self._build_source()
        renderer = self._build_renderer()
        enricher = self._build_enrichment_pipeline()
        engine = self._build_topology_engine()
        layout = AdaptiveLayoutAlgorithm()
        policy = RenderPolicy(self._config.render_policy, capabilities=renderer.capabilities())

        raw = source.fetch_hosts(HostQuery())
        enriched = enricher.enrich(raw)

        rendered: list[RenderedMap] = []
        errors: list[str] = []

        for label, host_subset, map_name in self._render_targets(enriched):
            self._safe_render(
                label=label,
                hosts=host_subset,
                map_name=map_name,
                engine=engine,
                layout=layout,
                policy=policy,
                renderer=renderer,
                rendered=rendered,
                errors=errors,
            )

        return PipelineRunReport(rendered=rendered, errors=errors)
```

- [ ] **Step 4: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/test_pipeline.py -v -k "RenderTargets"`
Expected: PASS — iterator yields four targets in the documented order.

Run: `.venv/bin/pytest tests/unit/test_pipeline.py -v`
Expected: PASS — every existing pipeline test still passes since `_safe_render` and `_render_for_subset` are unchanged.

- [ ] **Step 5: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/pipeline.py tests/unit/test_pipeline.py
git commit -m "$(cat <<'EOF'
refactor(pipeline): extract _render_targets iterator (P1)

Three near-identical render blocks become one loop over (label, host_subset, map_name) tuples. Same outputs, less repetition.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task I.2 — Narrow render-loop exception tuple

**Files:**
- Modify: `src/zabbix_automap/pipeline.py:130-136` (drop ValueError/KeyError/RuntimeError, add APIRequestError/ProcessingError)
- Modify: `src/zabbix_automap/pipeline.py:80-81` (import the new exception types)
- Modify: `tests/unit/test_pipeline.py` (assert genuine bugs propagate)

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/test_pipeline.py`:

```python
class TestNarrowExceptions:
    def test_genuine_typeerror_propagates(self) -> None:
        """A TypeError from a programming bug must NOT be swallowed."""
        import pytest

        from zabbix_automap.config.app import AppConfig
        from zabbix_automap.contracts import RenderPlan, RenderedMap
        from zabbix_automap.pipeline import Pipeline
        from zabbix_automap.renderers._testing import CapturingMapRenderer
        from zabbix_automap.sources._testing import FakeMonitoringSource

        cfg = AppConfig.model_validate(
            {
                "source": {"type": "zabbix"},
                "renderer": {
                    "type": "zabbix_sysmap",
                    "automap_name_prefix": "automap-",
                },
                "output": {"unscoped_map": True},
            }
        )

        # Build a renderer that raises TypeError from render().
        class _BoomRenderer(CapturingMapRenderer):
            def render(self, plan: RenderPlan) -> RenderedMap:
                raise TypeError("programming bug")

        source = FakeMonitoringSource(hosts=[])
        renderer = _BoomRenderer()
        pipeline = Pipeline(cfg, source=source, renderer=renderer)
        with pytest.raises(TypeError, match="programming bug"):
            pipeline.run()

    def test_apirequest_error_recorded_in_errors(self) -> None:
        from zabbix_utils.exceptions import APIRequestError

        from zabbix_automap.config.app import AppConfig
        from zabbix_automap.contracts import RenderPlan, RenderedMap
        from zabbix_automap.pipeline import Pipeline
        from zabbix_automap.renderers._testing import CapturingMapRenderer
        from zabbix_automap.sources._testing import FakeMonitoringSource

        cfg = AppConfig.model_validate(
            {
                "source": {"type": "zabbix"},
                "renderer": {
                    "type": "zabbix_sysmap",
                    "automap_name_prefix": "automap-",
                },
                "output": {"unscoped_map": True},
            }
        )

        class _APIErrRenderer(CapturingMapRenderer):
            def render(self, plan: RenderPlan) -> RenderedMap:
                raise APIRequestError("zabbix down")

        source = FakeMonitoringSource(hosts=[])
        renderer = _APIErrRenderer()
        pipeline = Pipeline(cfg, source=source, renderer=renderer)
        report = pipeline.run()
        assert any("zabbix down" in err for err in report.errors)
```

- [ ] **Step 2: Run tests, expect fail**

Run: `.venv/bin/pytest tests/unit/test_pipeline.py::TestNarrowExceptions -v`
Expected: FAIL — current `_RENDER_LOOP_EXCEPTIONS` includes `ValueError`/`KeyError`/`RuntimeError` (which would catch `TypeError`'s subclass... wait, no, TypeError is not in the tuple, so it should propagate already). Adjust the test if it passes — the asserted behaviour for `TypeError` likely passes; the fail is the ValueError-no-longer-caught case below.

Add a more specific failing test:

```python
class TestNarrowExceptions:
    def test_value_error_no_longer_caught(self) -> None:
        """A ValueError (programming bug like 'x' in dict.keys()) propagates."""
        import pytest

        from zabbix_automap.config.app import AppConfig
        from zabbix_automap.contracts import RenderPlan, RenderedMap
        from zabbix_automap.pipeline import Pipeline
        from zabbix_automap.renderers._testing import CapturingMapRenderer
        from zabbix_automap.sources._testing import FakeMonitoringSource

        cfg = AppConfig.model_validate(
            {
                "source": {"type": "zabbix"},
                "renderer": {
                    "type": "zabbix_sysmap",
                    "automap_name_prefix": "automap-",
                },
                "output": {"unscoped_map": True},
            }
        )

        class _ValErrRenderer(CapturingMapRenderer):
            def render(self, plan: RenderPlan) -> RenderedMap:
                raise ValueError("oops")

        source = FakeMonitoringSource(hosts=[])
        pipeline = Pipeline(cfg, source=source, renderer=_ValErrRenderer())
        with pytest.raises(ValueError, match="oops"):
            pipeline.run()
```

This case currently SUCCEEDS (the report records `oops` in errors); after the change, it must propagate.

- [ ] **Step 3: Narrow the exception tuple**

In `src/zabbix_automap/pipeline.py`, replace `_RENDER_LOOP_EXCEPTIONS` (lines 130-136) with:

```python
# Exception types we treat as "expected, isolate per-map" failures during
# the per-client / admin / unscoped render loop. Backend transport errors
# and our own controlled RenderError are caught; ValueError/KeyError/etc
# propagate so programming bugs cannot hide behind a per-map "error" entry.
_RENDER_LOOP_EXCEPTIONS: tuple[type[BaseException], ...] = (
    APIRequestError,
    ProcessingError,
    OSError,
    RenderError,
)
```

Add the import at the top of the file (next to the other `zabbix_utils` imports):

```python
from zabbix_utils.exceptions import APIRequestError, ProcessingError
```

(Verify: this import may already be present indirectly via `renderers/zabbix_sysmap.py`. Add the explicit import in `pipeline.py` so the exception tuple compiles.)

- [ ] **Step 4: Run tests, expect pass**

Run: `.venv/bin/pytest tests/unit/test_pipeline.py -v`
Expected: PASS — `ValueError`/`TypeError` propagate; `APIRequestError`/`ProcessingError`/`OSError`/`RenderError` recorded.

- [ ] **Step 5: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/zabbix_automap/pipeline.py tests/unit/test_pipeline.py
git commit -m "$(cat <<'EOF'
refactor(pipeline): narrow render-loop exception tuple (P2)

Drop ValueError/KeyError/RuntimeError from per-map catch. Programming bugs in topology/layout/policy now fail loud. APIRequestError/ProcessingError/OSError/RenderError stay caught as expected per-map transport failures.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

**Phase I done when:**
- [ ] P1 (extract render targets) — I1 closed.
- [ ] P2 (narrow exceptions) — I2 closed.
- [ ] `scripts/qa.sh` exits 0.

---

## Phase J — Tests + property invariants

**Orientation.** Phase J ships the regression net the rest of the plan relies on. J1 expresses two topology invariants as Hypothesis properties — "every node carries `applied_rules`" and "every link has an `lca_node_id`". J2 plumbs a single visual smoke test into `scripts/qa.sh` so geometry regressions surface in the QA gate without requiring full Docker. J3 finalises the project-wide Definition-of-Done in `docs/architecture.md`.

### Task J.1 — Topology property invariants

**Files:**
- Create: `tests/unit/topology/test_invariants.py`

- [ ] **Step 1: Write the property tests**

Create `tests/unit/topology/test_invariants.py`:

```python
"""Topology invariants — Hypothesis properties over generated host lists.

Properties:
    - every non-root node carries at least one applied_rules entry,
    - every link has a non-empty lca_node_id.

These are the regression net that catches future rules forgetting to
register provenance or skipping ``finalize_links``.
"""

from __future__ import annotations

import string

from hypothesis import given, settings
from hypothesis import strategies as st

from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    NodeMetadata,
    NodeType,
    RawHostFacts,
    ResolvedField,
)
from zabbix_automap.topology.engine import RuleEntry, TopologyEngine
from zabbix_automap.topology.rules import RULES


def _string() -> st.SearchStrategy[str]:
    return st.text(
        alphabet=string.ascii_letters + string.digits + "-_",
        min_size=1,
        max_size=8,
    )


def _enriched_host() -> st.SearchStrategy[EnrichedHost]:
    return st.builds(
        lambda hid, name, city, role, networks, peers: EnrichedHost(
            raw=RawHostFacts(
                source="hyp",
                host_id=hid,
                technical_name=name,
                display_name=name,
            ),
            location=ResolvedField(value="EU", source="t", confidence=1.0),
            city=ResolvedField(value=city, source="t", confidence=1.0),
            role=ResolvedField(value=role, source="t", confidence=1.0),
            segment=None,
            clients=ResolvedField(
                value=frozenset(), source="default", confidence=0.0
            ),
            networks=ResolvedField(
                value=list(networks), source="t", confidence=1.0
            ),
            peers=ResolvedField(
                value=frozenset(peers), source="t", confidence=1.0
            ),
        ),
        hid=_string(),
        name=_string(),
        city=st.sampled_from(["Moscow", "Berlin"]),
        role=st.sampled_from(["vm", "router", "hypervisor"]),
        networks=st.lists(
            st.sampled_from(["10.0.0.0/24", "10.0.1.0/24", "192.168.0.0/24"]),
            max_size=2,
        ),
        peers=st.lists(_string(), max_size=2),
    )


def host_lists() -> st.SearchStrategy[list[EnrichedHost]]:
    return st.lists(_enriched_host(), min_size=1, max_size=8)


def _walk(node: HierarchyNode):
    yield node
    for child in node.children:
        yield from _walk(child)


def _build_engine() -> TopologyEngine:
    entries: list[RuleEntry] = []
    for spec in RULES.values():
        entries.append(
            RuleEntry(
                rule=spec.rule_cls(),
                params=spec.params_cls(),
                enabled=True,
            )
        )
    return TopologyEngine(rules=entries)


@settings(max_examples=20, deadline=None)
@given(host_lists())
def test_no_node_with_empty_applied_rules(hosts):
    engine = _build_engine()
    report = engine.build(hosts)
    nodes = list(_walk(report.tree.root))
    for node in nodes:
        if node.id == "root":
            continue
        assert node.metadata.applied_rules, (
            f"node {node.id} has no applied_rules — rule provenance lost"
        )


@settings(max_examples=20, deadline=None)
@given(host_lists())
def test_every_link_has_lca(hosts):
    engine = _build_engine()
    report = engine.build(hosts)
    for link in report.tree.links:
        assert link.lca_node_id, (
            f"link {link.source_id}->{link.target_id} has no lca_node_id"
        )
```

- [ ] **Step 2: Run property tests**

Run: `.venv/bin/pytest tests/unit/topology/test_invariants.py -v`
Expected: PASS — every Phase B rule stamps `applied_rules` (via `add_node`/`ensure_container` plumbing), every link gets `lca_node_id` from `finalize_links`. If a counter-example surfaces, fix the offending rule before continuing.

- [ ] **Step 3: Run full check**

Run: `scripts/check.sh`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add tests/unit/topology/test_invariants.py
git commit -m "$(cat <<'EOF'
test(topology): Hypothesis invariants for applied_rules and lca_node_id (Q2)

Two properties: every non-root node carries applied_rules, every link has lca_node_id. Regression net for future rules.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task J.2 — Visual smoke in `qa.sh`

**Files:**
- Modify: `scripts/qa.sh` (append visual smoke at end)
- Create: `tests/integration/test_visual_smoke.py` (single tiny case)

- [ ] **Step 1: Write the visual smoke test**

Create `tests/integration/test_visual_smoke.py`:

```python
"""Visual smoke — single hermetic geometry assertion.

Runs against an in-memory Pipeline (FakeMonitoringSource + CapturingMapRenderer);
no Docker required. Heavier visual-regression coverage stays in
``tests/integration/test_visual.py`` and is gated by ``scripts/test-visual.sh``.
"""

from __future__ import annotations

from zabbix_automap.config.app import AppConfig
from zabbix_automap.contracts import RawHostFacts, ResolvedField
from zabbix_automap.contracts.enriched import EnrichedHost
from zabbix_automap.pipeline import Pipeline
from zabbix_automap.renderers._testing import CapturingMapRenderer
from zabbix_automap.sources._testing import FakeMonitoringSource


def _host(host_id: str, name: str) -> RawHostFacts:
    return RawHostFacts(
        source="hyp",
        host_id=host_id,
        technical_name=name,
        display_name=name,
    )


def test_smoke_minimal_topology() -> None:
    """A 2-host map renders with both hosts at distinct, in-canvas positions."""
    cfg = AppConfig.model_validate(
        {
            "source": {"type": "zabbix"},
            "renderer": {
                "type": "zabbix_sysmap",
                "automap_name_prefix": "automap-",
            },
            "output": {"unscoped_map": True},
            "topology": {
                "rules": [
                    {
                        "rule": "initial_placement",
                        "params": {"grouping_field_path": ["city"]},
                        "enabled": True,
                    }
                ]
            },
            "enrichment": {
                "resolvers": {
                    "city": {
                        "sources": [
                            {"type": "default", "value": "Moscow"}
                        ],
                        "multi": False,
                    }
                }
            },
        }
    )
    source = FakeMonitoringSource(hosts=[_host("1", "h1"), _host("2", "h2")])
    renderer = CapturingMapRenderer()
    pipeline = Pipeline(cfg, source=source, renderer=renderer)
    report = pipeline.run()

    assert report.errors == []
    plan = renderer.plans[-1]  # most recent plan
    assert "host:1" in plan.element_visuals
    assert "host:2" in plan.element_visuals

    h1_geom = plan.layout.tree.root.children[0].children[0].geometry
    h2_geom = plan.layout.tree.root.children[0].children[1].geometry
    assert h1_geom is not None and h2_geom is not None
    # Distinct positions, both inside canvas.
    assert (h1_geom.x, h1_geom.y) != (h2_geom.x, h2_geom.y)
    canvas = plan.layout.canvas
    for geom in (h1_geom, h2_geom):
        assert canvas.x <= geom.x
        assert geom.x + geom.width <= canvas.x + canvas.width
        assert canvas.y <= geom.y
        assert geom.y + geom.height <= canvas.y + canvas.height
```

(Adjust attribute names if `CapturingMapRenderer` exposes `last_plan` instead of `plans`. Match the existing fake's surface.)

- [ ] **Step 2: Run smoke test**

Run: `.venv/bin/pytest tests/integration/test_visual_smoke.py -v`
Expected: PASS.

- [ ] **Step 3: Append visual smoke to `scripts/qa.sh`**

In `scripts/qa.sh`, immediately before the final `echo "==> ALL QA GATES PASSED"` line, add:

```bash
echo
echo "==> visual smoke (1 case)"
.venv/bin/pytest tests/integration/test_visual_smoke.py -q
```

- [ ] **Step 4: Run full QA gate**

Run: `scripts/qa.sh`
Expected: PASS — every gate green, smoke test included.

- [ ] **Step 5: Commit**

```bash
git add scripts/qa.sh tests/integration/test_visual_smoke.py
git commit -m "$(cat <<'EOF'
test(qa): include single visual smoke case in qa.sh (Q1)

A 2-host hermetic geometry assertion (no Docker) runs at the end of qa.sh. Heavier visual-regression coverage stays in scripts/test-visual.sh.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

### Task J.3 — Document the final Definition of Done

**Files:**
- Modify: `docs/architecture.md` (append "Definition of done — topology follow-ups")

- [ ] **Step 1: Append the section**

Append to `docs/architecture.md`:

```markdown
## Definition of done — topology follow-ups (2026-05-08)

The `feat/topology-followups` branch is shippable when all of the following hold:

- [ ] Every review finding from the post-refactor audit (T1–T11, L1–L7,
      R1–R3, Z1–Z5, E1–E3, P1–P2, Q1–Q2) is closed or explicitly deferred
      (Z5 is documentation-only).
- [ ] `scripts/qa.sh` exits 0, including the visual smoke case.
- [ ] `pytest --cov-fail-under=90` holds.
- [ ] No suppressions added to source code (`# type: ignore`, `# noqa`,
      `# pylint: disable`, `# nosec`, `# pragma: no cover` are all
      forbidden).
- [ ] `docs/plugins.md`, `docs/architecture.md`, `docs/contracts.md` are
      updated to reflect:
    - declarative rules section in `plugins.md` (Phase D),
    - LOCALNET/INTERNET healthstate workaround in `architecture.md` (Phase G5),
    - `NodeMetadata.kind` / `NodeMetadata.extra` / `geometry_hint`
      conventions in `contracts.md`,
    - `LinkVisual.metric_template` placeholder syntax in `contracts.md`.
- [ ] Branch merged to `main` via `--no-ff`, single merge commit, worktree
      removed.
```

- [ ] **Step 2: Verify docs render**

Run: `grep -nE "TBD|TODO|FIXME" docs/architecture.md`
Expected: no matches.

- [ ] **Step 3: Update `docs/contracts.md` for `NodeMetadata` / `LinkVisual`**

Append to `docs/contracts.md`:

```markdown
## NodeMetadata fields (post-2026-05-08)

| Field | Type | Set by | Read by |
|---|---|---|---|
| `host` | `EnrichedHost \| None` | `initial_placement` (always) | renderer (icon by role/host); render policy (label vars) |
| `source_node_id` | `str \| None` | `create_reference` | LCA / dedup logic |
| `applied_rules` | `list[str]` | every mutator (auto-recorded by `ctx.rule(...)`) | doctor/explain commands; J1 invariant |
| `kind` | `str \| None` | rules — see table below | rules disambiguating structurally-similar nodes |
| `extra` | `dict[str, str]` | rules — typed metadata bag | rules reading per-node properties |
| `geometry_hint` | `str \| None` | `initial_placement` (gateway → "bottom") | `AdaptiveLayoutAlgorithm` |

### Documented `kind` values

| Producer | `kind` | `extra` |
|---|---|---|
| `initial_placement` | `field_name` (e.g. `"location"`, `"city"`, `"role"`) | — |
| `hypervisor.subnet_subblocks` | `"subnet_subblock"` | `{"subnet": "<cidr>"}` |
| `localnet.placement` | `"subnet_localnet"` | `{"subnet": "<cidr>"}` |
| `router.outer_connectivity` | `"router_localnet"` | `{"subnet": "<cidr>"}` |
| `internet.clouds` | `"internet_cloud"` | — |

### Documented `geometry_hint` values

| Value | Meaning | Layout effect |
|---|---|---|
| `"bottom"` | Place at the bottom row of the parent (gateway-style) | child placed below all non-bottom-hinted children |
| `"edge"` | Reserved for future edge-of-canvas placement | currently no-op (treated as default) |
| `"center"` | Reserved for future center placement | currently no-op |
| `None` | Default placement | grid layout |

## LinkVisual.metric_template

Backend-agnostic metric placeholder syntax: `${in}` and `${out}`. The
renderer materialises these to backend-specific macros:

- Zabbix sysmap: `{?last(/<technical_host>/<key>)}`
- Future Prometheus/Grafana: `rate(<key>[1m])` (when implemented)

A non-empty `metric_template` wins over `label_text`. To render a literal
label without metrics, set `metric_template=""` and put the literal text in
`label_template` (which becomes `LinkVisual.label_text`).
```

- [ ] **Step 4: Run docs grep**

Run: `grep -nE "TBD|TODO|FIXME|fill in" docs/contracts.md docs/architecture.md docs/plugins.md`
Expected: no matches.

- [ ] **Step 5: Run full QA gate**

Run: `scripts/qa.sh`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add docs/architecture.md docs/contracts.md
git commit -m "$(cat <<'EOF'
docs: definition of done + NodeMetadata/LinkVisual conventions

Document the kind/extra/geometry_hint conventions, the metric_template placeholder syntax, and the per-finding completion checklist for the topology follow-ups branch.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

**Phase J done when:**
- [ ] Q2 (topology invariants) — J1 closed.
- [ ] Q1 (visual smoke in qa.sh) — J2 closed.
- [ ] Definition of done published — J3 closed.
- [ ] `scripts/qa.sh` exits 0.
- [ ] All 30 review findings (T1–T11, L1–L7, R1–R3, Z1–Z5, E1–E3, P1–P2, Q1–Q2) closed or explicitly deferred (Z5).
