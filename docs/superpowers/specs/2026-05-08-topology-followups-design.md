# Topology Follow-ups Design

> Implementation phase: 10 sequential phases, subagent-driven-development, big-bang merge to `main` via `--no-ff`. Breaking changes allowed (no back-compat shims).

## Goal

Close all 30 review findings from the post-refactor audit (2026-05-08) — eliminate structural fragility, abstraction leaks, and performance hot spots before the move to a real-Zabbix deployment.

## Architecture overview

Ten phases grouped by code locality and dependency. Phase A defines the new contracts; phases B–J consume them. Each phase ships behind:

1. spec-compliance review (haiku),
2. code-quality review (Opus),
3. green `scripts/qa.sh` (ruff / format / mypy / pylint / bandit / vulture / deptry / pytest --cov-fail-under=90).

No phase merges into the next until QA gates are green. Breaking contract changes (`NodeMetadata.kind`, `LinkVisual` shape, `TopologyEngine.build()` return type, single `RULES` registry) propagate cleanly because all consumers live in this codebase.

## Cross-cutting principles

- **No suppressions.** Pre-existing rule. Every new line of code must pass `qa.sh` without `# type: ignore` / `# noqa` / `# pylint: disable` / `# nosec` / `# pragma: no cover`.
- **No back-compat shims.** Single-codebase migration; outdated callers are updated, not bridged.
- **Provenance preserved.** `applied_rules` on every node/link, `BuildReport.rule_failures` for swallowed errors.
- **Capabilities-driven.** Layout consults `RendererCapabilities` for font metrics and label budget; renderer prefetch via cached lookup.

---

## Phase A — Contracts foundation

Pre-requisite for B–J. Touches: `contracts/`, `topology/engine.py`, `topology/rules/__init__.py`, `pipeline.py`, `render_policy/policy.py`, `contracts/render.py`.

### A1 — Single rule registry (T6, P3)

`src/zabbix_automap/topology/rules/__init__.py`:

```python
RULES: dict[str, RuleSpec] = {
    "initial_placement": RuleSpec(InitialPlacementRule, InitialPlacementParams),
    "hypervisor.subnet_subblocks": RuleSpec(HypervisorSubnetSubblocksRule, HypervisorSubnetSubblocksParams),
    ...
}
```

Where `RuleSpec` is a frozen dataclass:

```python
@dataclass(frozen=True)
class RuleSpec:
    rule_cls: type[TopologyRule]
    params_cls: type[BaseModel]
```

Drop `_PARAMS_FOR` from `pipeline.py`. `Pipeline._make_rule_entry()` reads both classes from one lookup.

### A2 — `BuildReport` with rule failures (T8)

`src/zabbix_automap/topology/engine.py`:

```python
@dataclass
class BuildReport:
    tree: TopologyTree
    rule_failures: list[RuleFailure]

@dataclass(frozen=True)
class RuleFailure:
    rule_name: str
    error_type: str
    message: str
```

`TopologyEngine.build()` returns `BuildReport`. Signature change is breaking.

`Pipeline._render_for_subset()` extracts `report.tree` for downstream layout, appends `report.rule_failures` to `PipelineRunReport.errors` with prefix `f"rule {failure.rule_name}: {failure.message}"`.

### A3 — `NodeMetadata.kind` for structural classification (T1, T3)

`src/zabbix_automap/contracts/topology.py`:

```python
@dataclass
class NodeMetadata:
    host: EnrichedHost | None = None
    source_node_id: str | None = None
    applied_rules: list[str] = field(default_factory=list)
    kind: str | None = None  # NEW: rule-defined classifier (e.g. "subnet_subblock", "router_localnet", "host_localnet")
    extra: dict[str, str] = field(default_factory=dict)  # NEW: rule-defined typed metadata bag (string-only for serialisation safety)
```

Conventions for `kind` (documented in `docs/plugins.md` per phase D):

| Producer | `kind` value |
|---|---|
| `hypervisor.subnet_subblocks` | `"subnet_subblock"` |
| `localnet.placement` (cloud) | `"subnet_localnet"` |
| `router.outer_connectivity` (cloud) | `"router_localnet"` |
| `internet.clouds` (cloud) | `"internet_cloud"` |

Phase B rewrites `_is_inner_router` / `_subnet_of_container` / cloud detection to read `kind` instead of parsing labels.

### A4 — Structured `LinkVisual` for backend-agnostic metric rendering (R1)

`src/zabbix_automap/contracts/render.py`:

```python
@dataclass(frozen=True)
class LinkVisual:
    label_text: str       # plain text part of the label (e.g. result of template rendering with metric placeholders unsubstituted)
    style: str            # "solid" | "dashed"
    in_metric: ItemRef | None = None
    out_metric: ItemRef | None = None
    metric_template: str = ""  # e.g. "↑${in} ↓${out}" — renderer substitutes ${in}/${out} with backend-specific syntax
```

`RenderPolicy._link_context()` no longer emits Zabbix `{?last(...)}` macros. Instead `RenderPolicy._link_visual()` populates structured fields and a `metric_template` that the renderer materialises.

`ZabbixSysmapRenderer._link_payload()`:

```python
def _link_label(self, visual: LinkVisual) -> str:
    if visual.metric_template:
        in_macro = (
            f"{{?last(/{visual.in_metric.technical_host}/{visual.in_metric.key})}}"
            if visual.in_metric else ""
        )
        out_macro = (
            f"{{?last(/{visual.out_metric.technical_host}/{visual.out_metric.key})}}"
            if visual.out_metric else ""
        )
        return string.Template(visual.metric_template).safe_substitute(in=in_macro, out=out_macro)
    return visual.label_text
```

Convention: link rules populate **either** `metric_template` (renderer materialises macros) **or** `label_text` (literal string). When both are set, `metric_template` wins — the design assumes mutually-exclusive use.

Future Prometheus/Grafana renderers substitute their own metric syntax with the same `metric_template` field.

### A5 — Tests

- `tests/unit/contracts/test_node_metadata.py` — `kind` and `extra` defaults, equality.
- `tests/unit/contracts/test_link_visual.py` — structured fields, `metric_template` no-substitution case.
- `tests/unit/topology/test_engine.py` — `BuildReport` returned, `rule_failures` populated when a rule raises.
- `tests/unit/topology/test_rules_registry.py` — `RuleSpec` lookup, every key produces both classes.

---

## Phase B — Topology rules adopt new contracts

Touches: 5 of 8 rule files; `topology/context.py`.

### B1 — `ensure_container` URL-encode label in id (T2)

`src/zabbix_automap/topology/context.py`:

```python
import urllib.parse

def ensure_container(self, parent_id: str, label: str, *, kind: str | None = None) -> HierarchyNode:
    safe_segment = urllib.parse.quote(label, safe="")
    node_id = f"{parent_id}/{safe_segment}"
    ...
    metadata=NodeMetadata(
        applied_rules=[self._active_rule] if self._active_rule else [],
        kind=kind,
    )
```

`label` is preserved verbatim for display; only the id segment is escaped. Existing rules pass `kind=` where applicable (B3).

### B2 — Rules emit `kind` (T1, T3)

| Rule file | Set `kind` on |
|---|---|
| `initial_placement.py` | every level container created from `grouping_field_path` → `kind=field_name` (e.g. `"location"`, `"city"`, `"role"`) |
| `hypervisor_subnet_subblocks.py` | sub-container → `"subnet_subblock"`, store `extra["subnet"]=subnet` |
| `localnet_placement.py` | localnet cloud → `"subnet_localnet"`, store `extra["subnet"]=subnet` |
| `router_outer_connectivity.py` | localnet cloud → `"router_localnet"`, store `extra["subnet"]=subnet` |
| `internet_clouds.py` | internet cloud → `"internet_cloud"` |

`initial_placement` setting `kind=field_name` is what gives B5 a stable handle to filter on (e.g. `kind="city"` for tenant ancestor matching).

### B3 — `router.inner_placement` looks up `kind` instead of `'/'` parsing (T1)

`router_outer_connectivity._is_inner_router`:

```python
def _is_inner_router(ctx: TopologyContext, router_node_id: str) -> bool:
    parent = ctx.parent_of(router_node_id)
    while parent is not None and parent.id != "root":
        if parent.metadata.kind == "subnet_subblock":
            return True
        parent = ctx.parent_of(parent.id)
    return False
```

Drop the `"/" in parent.label` heuristic.

### B4 — `localnet.placement` reads subnet from `metadata.extra` (T5)

`localnet_placement._subnet_of_container`:

```python
def _subnet_of_container(self, container: HierarchyNode) -> str | None:
    if container.metadata.kind == "subnet_subblock":
        return container.metadata.extra.get("subnet")
    return None
```

`hypervisor.subnet_subblocks` stores `subnet` in `extra` when creating the sub-container. Drop the "first VM child's first network" heuristic.

### B5 — `router.outer_connectivity` filter by common ancestor (T4)

```python
def _shares_ancestor(ctx: TopologyContext, node_id_a: str, node_id_b: str, ancestor_kind: str) -> bool:
    """True iff a and b have a common ancestor with the given kind."""
    a_ancestors = _ancestors_with_kind(ctx, node_id_a, ancestor_kind)
    b_ancestors = _ancestors_with_kind(ctx, node_id_b, ancestor_kind)
    return bool(a_ancestors & b_ancestors)
```

Default ancestor kind: city-level container. `InitialPlacementRule` already creates a city container at depth 2 (configurable); set its `kind = "city"` so the filter has something to look for. Without a tenant-segregated ancestor, fall back to current behaviour (single-tenant deployments).

`router.outer_connectivity` filters `find_nodes(node_type=CONTAINER, predicate=_matches_subnet)` to only those where `_shares_ancestor(ctx, router_id, container_id, "city")` (or whatever ancestor kind is configured).

### B6 — Tests

Per-rule test files extended:
- `tests/unit/topology/rules/test_router_outer_connectivity.py` — overlapping CIDR with two cities → router connects only to its own city's hypervisor container.
- `tests/unit/topology/rules/test_localnet_placement.py` — subnet read from `kind=subnet_subblock` metadata.
- `tests/unit/topology/rules/test_router_inner_placement.py` — inner detection via `kind`, label with `/` (e.g. `"HA/Pair"`) does not false-positive.

---

## Phase C — Topology context perf

Touches: `topology/context.py`, `topology/lca.py`.

### C1 — Inverse parent index (T9, T10)

`TopologyContext`:

```python
self._parent_of: dict[str, str | None] = {tree.root.id: None}
```

`add_node` / `move_node` / `remove_node` / `create_reference` / `ensure_container` maintain `_parent_of`. `_find_parent` becomes a one-line lookup.

### C2 — Cached path-to-node + LCA (T11)

`topology/lca.py`:

```python
def finalize_links(tree: TopologyTree) -> None:
    cache = _build_path_cache(tree.root)
    for link in tree.links:
        if not link.lca_node_id:
            link.lca_node_id = _lca_from_cache(cache, link.source_id, link.target_id, tree.root.id)


def _build_path_cache(root: HierarchyNode) -> dict[str, list[str]]:
    cache: dict[str, list[str]] = {}
    _build_path_cache_walk(root, [], cache)
    return cache
```

LCA computation per link drops from O(N) DFS to O(min(|p1|,|p2|)). On a 1000-host topology with 2k links, this trims ~2 M ops to ~50 K ops.

### C3 — Tests

- `tests/unit/topology/test_context_perf.py` — `parent_of(id)` is O(1) (assert single dict access via mock — or measure relative time on 10k-node tree).
- `tests/unit/topology/test_lca.py` — extend to verify cache is built once per `finalize_links` invocation; correctness already covered.

---

## Phase D — DSL wiring (T7)

Touches: `pipeline.py`, `topology/declarative.py`, `tests/unit/topology/test_declarative.py` (extend), `tests/integration/test_visual.py` (one new case), `docs/plugins.md`.

### D1 — `Pipeline._make_rule_entry()` handles `rule: declarative`

```python
@staticmethod
def _make_rule_entry(rule_cfg: TopologyRuleConfig) -> RuleEntry:
    if rule_cfg.rule == "declarative":
        spec = DeclarativeRuleSpec.model_validate(rule_cfg.params)
        return RuleEntry(rule=DeclarativeRule(spec), params=BaseModel(), enabled=rule_cfg.enabled)

    spec = RULES.get(rule_cfg.rule)
    if spec is None:
        raise ValueError(f"Unknown topology rule: {rule_cfg.rule}")
    params = spec.params_cls.model_validate(rule_cfg.params)
    return RuleEntry(rule=spec.rule_cls(), params=params, enabled=rule_cfg.enabled)
```

`DeclarativeRule` already accepts and ignores `params: BaseModel`; pass an empty `BaseModel()` to satisfy the protocol.

### D2 — Integration test

`tests/integration/test_visual.py`: a new `config_declarative.yaml` adds a declarative rule grouping by `tag.ha_pair_id` over `role: router`; visual test asserts the expected container appears.

### D3 — Documentation

Section in `docs/plugins.md`: "Declarative rules", with the YAML example from `topology/declarative.py` docstring, supported `match` / `action` keys, available substitution variables, limitations (no link actions in v1).

---

## Phase E — Layout

Touches: `layout/adaptive.py`, `contracts/render.py`, `contracts/topology.py`, `tests/unit/layout/`.

### E1 — `REFERENCE` is a leaf type (L1)

```python
_LEAF_TYPES: frozenset[NodeType] = frozenset({
    NodeType.HOST, NodeType.GATEWAY, NodeType.INTERNET, NodeType.LOCALNET, NodeType.REFERENCE,
})
```

### E2 — Per-row max height for grid layout (L3)

`_grid_dims` switches from global `max_h` to per-row max; total height becomes `sum(row_max_heights) + padding * len(rows)`.

### E3 — Memo of `_compute_size` for unchanged subtrees (L2)

Across `icon_size × root_cols` iterations, leaf-cell widths and heights only depend on `host_size` and a node's `label`. Cache `(host_size, node_id) → (w, h)` for leaf nodes; recompute container sizes (depend on children layout). Net: ~5x fewer leaf-size recomputes for typical topology.

### E4 — Padding-per-depth (L4)

`AdaptiveLayoutAlgorithm.__init__` accepts:

```python
padding_by_depth: list[int] | None = None  # default: [40, 32, 24, 20, 16] (clamps by len-1 for deeper)
```

`_compute_size` / `_place_children` receive a `depth: int` parameter; padding for level `d` is `padding_by_depth[min(d, len(padding_by_depth)-1)]`.

If `padding_by_depth` is None, use the legacy single `padding` everywhere (back-compat for callers passing `padding=` kw).

### E5 — `geometry_hint` in NodeMetadata (L5)

```python
@dataclass
class NodeMetadata:
    ...
    geometry_hint: Literal["bottom", "edge", "center"] | None = None
```

`_place_children` for `hint == "bottom"` reproduces the current gateway-at-bottom behaviour; gateway nodes are flagged `geometry_hint="bottom"` by `initial_placement` rule. Future primitives (firewall, edge nodes) set the hint without layout changes.

### E6 — Font metrics via `RendererCapabilities` (L6)

`contracts/render.py`:

```python
@dataclass(frozen=True)
class RendererCapabilities:
    ...
    font_char_px: int = 5         # NEW
    label_below_icon_px: int = 36 # NEW
    container_label_px: int = 20  # NEW (currently absorbed into _LABEL_BELOW_ICON_PX)
```

`AdaptiveLayoutAlgorithm.compute()` reads `capabilities.font_char_px` etc. instead of module-level constants. `ZabbixSysmapRenderer.capabilities()` populates with the existing values.

### E7 — Property tests for nested containers (L7)

`tests/unit/layout/test_adaptive_algorithm.py`: a Hypothesis strategy generating 3–5 levels of nested containers + leaf hosts; properties:
- no overlap among any pair of leaves at any level,
- every node's geometry inside its parent's geometry,
- root canvas matches `LayoutResult.canvas`.

---

## Phase F — Render policy cleanup

Touches: `render_policy/policy.py`, `render_policy/templating.py`, tests.

### F1 — Finish R1 — RenderPolicy emits structured `LinkVisual`

`RenderPolicy._link_visual()`:

```python
return LinkVisual(
    label_text=render_label(rule.visual.label_template, ctx),
    style=rule.visual.style,
    in_metric=link.in_metric,
    out_metric=link.out_metric,
    metric_template=rule.visual.metric_template,  # NEW field on LinkVisualSpec
)
```

Drop the `{?last(...)}` Zabbix-macro builder from `_link_context`. Templates use `${in}`/`${out}` placeholders; renderer substitutes.

### F2 — Coerce empty/None to "" in templating (R2)

`render_policy/templating.py`:

```python
def render_label(template: str, context: dict[str, Any]) -> str:
    str_context: dict[str, str] = {}
    for k, v in context.items():
        if v is None or v == "":
            str_context[k] = ""
            continue
        str_context[k] = str(v)
    return Template(template).safe_substitute(str_context)
```

### F3 — Drop dead-branch on `visual is None` (R3)

`RenderPolicy._element_visual()` always returns a non-None `ElementVisual`. `ZabbixSysmapRenderer._build_payload` removes `if visual is None: continue` and converts the missing-key case (root) to an explicit skip earlier in the loop.

---

## Phase G — Renderer (Zabbix sysmap)

Touches: `renderers/zabbix_sysmap.py`, `contracts/render.py`, tests.

### G1 — Image prefetch in `__init__` (Z1)

```python
def __init__(self, zapi, ...):
    ...
    self._image_index = self._prefetch_images()

def _prefetch_images(self) -> dict[str, str]:
    images: list[dict[str, Any]] = self._zapi.image.get(filter={"imagetype": 1}, output=["imageid", "name"])
    return {str(img["name"]): str(img["imageid"]) for img in images}
```

`_resolve_icon` now becomes a pure dict lookup with the `_(size)` / bare / fallback ladder unchanged but no API calls.

If `_prefetch_images()` raises (network error during construction), let it propagate — pipeline reports a startup failure.

### G2 — Race-safe upsert (Z2)

```python
def _upsert(self, name: str, payload: dict[str, Any]) -> str:
    existing = self._zapi.map.get(filter={"name": name}, output=["sysmapid"])
    if existing:
        sysmap_id = str(existing[0]["sysmapid"])
        try:
            self._zapi.map.update({"sysmapid": sysmap_id, **payload})
            return sysmap_id
        except (APIRequestError, ProcessingError) as exc:
            if "not found" in str(exc).lower() or "no permissions" in str(exc).lower():
                # Map vanished between get and update — fall through to create.
                pass
            else:
                raise
    result = self._zapi.map.create(payload)
    return str(result["sysmapids"][0])
```

### G3 — Cleanup: name AND marker (Z3)

```python
if not (name.startswith(self._name_prefix) and marker in description):
    continue
```

Documented in the docstring: marker alone is no longer sufficient (rename safety). Operators who rename automap maps lose cleanup eligibility — they must keep the prefix or accept manual cleanup.

### G4 — Drop unused `SELEM_MAP` / `supports_nested_maps` (Z4)

Remove `SELEM_MAP = 1` constant. Set `RendererCapabilities.supports_nested_maps = False` and document that nested maps are not currently produced (no rule emits them, no payload type uses them).

### G5 — LOCALNET / INTERNET healthstate (Z5)

This is a product decision, not a code fix. Document in `docs/architecture.md` under "Known limitations":

> LOCALNET and INTERNET nodes render as `SELEM_IMAGE` with no associated host, therefore they have no Zabbix-driven status colour. To monitor uplink degradation, deploy an external probe host (`internet-probe-<site>`) and wire it as a `NodeType.HOST` adjacent to the cloud — the probe's status drives the visible colour. A future spec may introduce `NodeType.UPLINK_PROBE` to formalise this pattern.

No code change in this phase.

---

## Phase H — Enrichment

Touches: `enrichment/`, `pipeline.py`, `contracts/enriched.py`, tests.

### H1 — Unify `PeerResolver` via `FieldResolver` (E1)

`EnrichedHost.peers` changes from `list[ResolvedField[str]]` to `ResolvedField[frozenset[str]]` — same shape as `clients`. Each peer name becomes a value in the merged set; provenance lives on the merged `ResolvedField` (`source = "macro,inventory"` etc).

`PeerResolver` is removed; `Pipeline._build_enrichment_pipeline()` constructs a `FieldResolver(sources=[...], multi=True)` from `EnrichmentConfig.peer_macros` + `peer_inventory_field` and wires it as `peers_resolver` into `EnrichmentPipeline`. The pipeline coerces to `frozenset[str]` the same way it does for `clients`.

`internet.peer_links` rule updates: iterate `host.peers.value` (frozenset of names) instead of the prior list of `ResolvedField`.

### H2 — Warn on coerce-failures (E2)

`EnrichmentPipeline._coerce_to_str` and `_coerce_to_strlist` log a warning with host id, field name, expected type, actual type when the value fails coercion. Return `None` (current behaviour) so callers keep working; visibility comes from logs.

### H3 — Typed extras via converter registry (E3)

```python
@dataclass(frozen=True)
class ResolvedExtras:
    """Type-narrowed access to extras fields with documented converters."""
    raw: dict[str, ResolvedField[object]]

    def as_str(self, key: str) -> str | None: ...
    def as_int(self, key: str) -> int | None: ...
    def as_bool(self, key: str) -> bool | None: ...
```

`EnrichedHost.extras` stays `dict[str, ResolvedField[object]]` for plugin freedom; consumers that want type safety go through `ResolvedExtras(host.extras).as_str(...)`. Callers updated in `internet_clouds._is_internet_facing`.

---

## Phase I — Pipeline cleanup

Touches: `pipeline.py`.

### I1 — Extract render-targets iterator (P1)

```python
def _render_targets(self, enriched: list[EnrichedHost]) -> Iterator[tuple[str, list[EnrichedHost], str]]:
    """Yield (label, host_subset, map_name) for each configured map."""
    prefix = self._config.renderer.automap_name_prefix
    if self._config.output.per_client_maps:
        for client in sorted(ClientScope.discover_clients(enriched)):
            yield f"client={client}", ClientScope.filter_for_client(enriched, client), f"{prefix}{client}"
    if self._config.output.admin_overview:
        yield "admin", enriched, f"{prefix}admin-overview"
    if self._config.output.unscoped_map:
        yield "unscoped", enriched, f"{prefix}global"
```

`run()` becomes a single loop over `_render_targets(enriched)`. Three near-identical blocks become one.

### I2 — Narrow exception tuple (P2)

```python
_RENDER_LOOP_EXCEPTIONS: tuple[type[BaseException], ...] = (
    APIRequestError,
    ProcessingError,
    OSError,
    RenderError,
)
```

Drop `ValueError`, `KeyError`, `RuntimeError` from the loop catch. Programming bugs in topology / layout / policy now fail loud.

---

## Phase J — Tests + property invariants

Touches: `tests/unit/topology/`, `tests/unit/layout/`, `scripts/qa.sh`, possibly `pyproject.toml`.

### J1 — Topology property invariants (Q2)

`tests/unit/topology/test_invariants.py`:

```python
@given(host_lists())
def test_no_node_with_empty_applied_rules(hosts):
    report = engine.build(hosts)
    walk = list(_walk(report.tree.root))
    assert all(n.metadata.applied_rules or n.id == "root" for n in walk)

@given(host_lists())
def test_every_link_has_lca(hosts):
    report = engine.build(hosts)
    assert all(link.lca_node_id for link in report.tree.links)
```

### J2 — Visual smoke in `qa.sh` (Q1)

Add at the end of `scripts/qa.sh`:

```bash
echo "→ visual smoke (1 case)"
"$VENV/bin/pytest" tests/integration/test_visual.py::test_smoke_minimal_topology -q
```

The smoke test runs against a tiny pre-rendered fixture (no Docker required), asserts DOM geometry of a known 2-host map. Heavier visual regression remains in `scripts/test-visual.sh`.

---

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| Phase A's contract changes ripple through every downstream test | A's test step rewrites assertions before B starts; QA gates green before merging A. |
| Image prefetch in `__init__` slows tests that mock `ZabbixAPI` | Mocks return empty list; `_image_index` becomes `{}`, lookup falls back as before. |
| `BuildReport` change breaks every test of `engine.build()` | Single sweep in A's test step: replace `tree = engine.build(...)` with `tree = engine.build(...).tree`. |
| `metric_template` in `LinkVisualSpec` breaks YAML configs that didn't set it | Default `metric_template = "${in}\n${out}"` matches current behaviour exactly. |
| Padding-per-depth causes regression in existing visual tests | Default `padding_by_depth=None` keeps legacy single-padding behaviour; opt-in only. |

## Out of scope (deferred)

- Phase G's Z5 (LOCALNET/INTERNET healthstate via external probe) — product decision, no code change here.
- A central `LayoutAlgorithm` registry — only one impl (`adaptive`), Protocol exists. Revisit when a second algorithm appears.
- IP allocator for factory primitives — generator-side concern, not a topology/layout issue.
- `--dry-run` actual implementation — CLI flag accepted, no-op; track as separate spec.

## Definition of done

- All 30 review findings addressed (see mapping below) or explicitly deferred (Z5).
- `scripts/qa.sh` green at every phase boundary.
- `pytest --cov-fail-under=90` holds.
- `docs/plugins.md`, `docs/architecture.md`, `docs/contracts.md` updated for every contract / convention change.
- `feat/topology-followups` merged to `main` via `--no-ff`, single merge commit, worktree removed.

### Mapping: review findings → phases

| Pt | Phase |
|---|---|
| T1 (kind for inner-router) | A3, B3 |
| T2 (URL-encode label in id) | B1 |
| T3 (kind disambiguates cloud kinds) | A3, B2 |
| T4 (ancestor filter for outer router) | B5 |
| T5 (subnet from metadata) | B4 |
| T6 / P3 (single rule registry) | A1 |
| T7 (DSL wiring) | D1 |
| T8 (BuildReport) | A2 |
| T9 / T10 (parent index) | C1 |
| T11 (cached LCA) | C2 |
| L1 (REFERENCE leaf) | E1 |
| L2 (memo) | E3 |
| L3 (per-row max) | E2 |
| L4 (padding per depth) | E4 |
| L5 (geometry_hint) | E5 |
| L6 (caps font metrics) | E6 |
| L7 (nested tests) | E7 |
| R1 (link metric structure) | A4, F1 |
| R2 (None/empty coerce) | F2 |
| R3 (drop dead branch) | F3 |
| Z1 (image prefetch) | G1 |
| Z2 (race-safe upsert) | G2 |
| Z3 (cleanup AND) | G3 |
| Z4 (SELEM_MAP cleanup) | G4 |
| Z5 (uplink healthstate) | G5 (deferred / documented) |
| E1 (peer resolver unify) | H1 |
| E2 (coerce warning) | H2 |
| E3 (typed extras) | H3 |
| P1 (extract render targets) | I1 |
| P2 (narrow exceptions) | I2 |
| Q1 (visual smoke in qa.sh) | J2 |
| Q2 (topology invariants) | J1 |
