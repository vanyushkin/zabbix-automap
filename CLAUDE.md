# zabbix-automap

CLI tool that automatically generates and maintains Zabbix network maps from host
metadata. The codebase is structured as a layered, plugin-extensible pipeline so the
core logic can be retargeted to other monitoring backends and other map renderers
without touching the topology, layout, or visual policy code.

## Tech Stack

- Python 3.11+
- `zabbix-utils` — Zabbix API client (official Zabbix SIA library; covered by hand-written stubs in `stubs/`)
- `pydantic` v2 — schemas at boundaries (config, plugin params, `TopologySpec`, `RenderPolicyConfig`)
- frozen `@dataclass` — internal pipeline contracts (`RawHostFacts`, `EnrichedHost`, `RenderPlan`, …)
- `pyyaml` — YAML parsing
- `typer` — CLI
- `faker` — deterministic synthetic metadata for the generator
- `pytest` (+ `pytest-cov`, `hypothesis`, `syrupy`) — testing
- `pytest-playwright` / `playwright` (Chromium) — visual integration tests
- `ruff` — linter + formatter (E, F, I, UP, B, SIM)
- `mypy` — strict typing, no suppressions allowed
- `pylint` — deep static analysis (10/10 target; config in `pyproject.toml`)
- `bandit` — security gate (`-ll` on `src/`)
- `vulture` — dead-code detection (min-confidence 80; whitelist in `vulture_whitelist.py`)
- `deptry` — dependency hygiene
- `pip-audit` — known-vulnerability scan (advisories don't block)
- `pytest --cov-fail-under=90` — coverage gate

## Quick Start

For a fresh checkout:

```bash
# 1. Install
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/playwright install chromium

# 2. Verify
scripts/qa quick                    # ~10s — lint + types + unit tests

# 3. Demo (Docker required)
scripts/demo                        # spins up Zabbix on :8080, generates demo map
# Open http://localhost:8080 → Maps → Inventory  (admin/zabbix)

# 4. Render against your own Zabbix
cp config.example.yaml my-config.yaml
# Edit my-config.yaml: set source.zabbix.url, api_token, host_filter_tag
.venv/bin/zabbix-automap map --config my-config.yaml
```

For debugging visual quality issues:

```bash
.venv/bin/zabbix-automap doctor my-config.yaml         # health-check + suggestions
.venv/bin/zabbix-automap explain my-config.yaml        # detailed score breakdown
.venv/bin/zabbix-automap sensitivity my-config.yaml    # per-knob sensitivity sweep
```

See [docs/observability.md](docs/observability.md) for the full debugging workflow and [docs/scoring-knobs.md](docs/scoring-knobs.md) for the knob cheatsheet.

## Architecture

```
YAML config
    │
    ▼
ZabbixMonitoringSource → MetadataEnricher → ClientScope → TopologyEngine
    → AdaptiveLayoutAlgorithm → EdgeRouter → RenderPolicy → ZabbixSysmapRenderer
```

Every layer takes a typed input from `contracts/` and produces a typed output. Layer
boundaries are enforced by mypy in strict mode. The whole pipeline is wired up by
`Pipeline` in `src/zabbix_automap/pipeline.py`, the only entry point the CLI needs.

### Module responsibilities

| Module | Does | Does NOT |
|---|---|---|
| `sources/` | Fetch raw host facts from a monitoring system (Zabbix adapter); resolve macros and items in batch | Topology decisions; business logic |
| `enrichment/` | Resolve semantic fields (`location`/`city`/`role`/`clients`/`networks`) from multiple metadata sources, with provenance | Know about topology or layout |
| `client_scope.py` | Filter `EnrichedHost` lists by client membership for per-client rendering | Source/render concerns |
| `topology/` | Apply the rule pipeline (12 built-in rules) to build `HierarchyTree` + links; finalise LCA on every link | Pixels, icons, monitoring specifics |
| `topology/rules/` | One-rule-per-file plugin point; each rule implements the `TopologyRule` Protocol | Direct tree manipulation; renderer concerns |
| `layout/` | Compute geometry (x/y/w/h, icon size, scale) via a pluggable `LayoutAlgorithm`; `layout/search/` enumerates layout/routing combos and scores them via `GeometryScorer` (`off`/`staged`/`smart`) | Don't know what a hypervisor is |
| `routing/` | Post-layout `EdgeRouter` strategies (`LaneTrack`/`GapFill`/`AStar`) inject `NodeType.WAYPOINT` nodes to bend links and place link labels off-collision | Touch host metadata; topology decisions |
| `render_policy/` | Decide visuals (icons, colors, label templates) per matching rules | API calls |
| `renderers/` | Translate `RenderPlan` to target-system API (Zabbix sysmap); idempotent via `automap_marker` | Topology decisions |
| `contracts/` | Typed dataclasses + pydantic models flowing between layers | Logic |
| `config/` | pydantic schemas for `AppConfig` and sub-configs | Business logic |
| `generator/` | Test data generation per `TopologySpec` (`generate` CLI command) | Map building |
| `generator/factories/` | One factory per `TopologyPrimitive` — creates hosts in monitoring matching the primitive | API calls (delegates to `MonitoringHostWriter`) |
| `cleanup/` | Safe map + host cleanup using marker conventions (`automap_marker`, tag prefix) | Topology decisions |
| `observability/` | `doctor` / `explain` / `sensitivity` CLI subsystems; `knob_registry` listing tunable `ScoreWeights`; powers visual-quality debugging workflow | Layout/routing decisions; production hot-path |
| `calibration/` | Closed-loop tuning of `ScoreWeights` via `random` / `grid` / `bayesian` (skopt) optimizers; fixture-set evaluation; `Calibrator` Protocol; opt-in Playwright validator that cross-checks `ScoringGeometry` vs rendered DOM | Runtime map building; pipeline state |

### Key data structures

The full set of typed contracts lives in `src/zabbix_automap/contracts/`. Skim that
package first when onboarding.

```python
RawHostFacts(source, host_id, technical_name, display_name, interfaces, inventory,
             tags, macros, groups, items)            # output of MonitoringSource

ResolvedField[T](value, source, confidence, detail)  # provenance for one field

EnrichedHost(raw, location, city, role, segment, clients, networks, peers, extras)
                                                      # output of MetadataEnricher

HierarchyNode(id, label, node_type, children, metadata, geometry)  # tree node
NodeMetadata(host, source_node_id, applied_rules)                  # provenance per node
TopologyLink(source_id, target_id, lca_node_id, in_metric, out_metric,
             label_placement, applied_rules)
TopologyTree(root, links)                                          # output of TopologyEngine

LayoutResult(tree, canvas, icon_size, scale)         # output of LayoutAlgorithm
RenderPlan(descriptor, layout, element_visuals, link_visuals)      # output of RenderPolicy
RenderedMap(target_id, name, url)                    # output of MapRenderer

# Generator-side declarative vocabulary (also matched by builder rules):
TopologyPrimitive  # base; concrete: RouterPrimitive, HypervisorClusterPrimitive,
                   # ServerGroupPrimitive
```

Node types: `container | host | gateway | internet | localnet | reference`.

## Python Environment

**Always use `.venv` for all Python commands.** Never use system `python`, `pytest`,
`ruff`, or `mypy` — they may resolve to the wrong version or miss installed packages.

```bash
# Activate once per shell session
source .venv/bin/activate

# Or invoke directly without activating
.venv/bin/python -m zabbix_automap map --config config.yaml
.venv/bin/pytest tests/unit/
.venv/bin/ruff check src tests
.venv/bin/mypy src tests
```

To recreate the venv from scratch:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/playwright install chromium
```

## Scripts

Eight scripts live in `scripts/`. Four are subcommand-driven (`qa`, `test`,
`stack`, `demo`); four are single-purpose (`visual-diff`, `regen-calibration-baseline`,
`regen-scoring-knobs-doc`, `scoring-correlation`). All are executable,
project-root-aware, and callable from any directory.

| Script | Purpose |
|---|---|
| `scripts/qa` | full shippable gate (lint + type + pylint + bandit + vulture + coverage + visual smoke; ~30s, no Docker) |
| `scripts/qa quick` | fast inner-loop verify (lint + format-check + mypy + unit pytest; ~10s, no Docker) |
| `scripts/qa fix` | auto-fix lint + format (writes files in place) |
| `scripts/test unit [pytest_args]` | unit tests (no Docker) |
| `scripts/test integration [pytest_args]` | integration tests against tests stack on 8081 (auto-managed) |
| `scripts/test visual [pytest_args]` | visual playwright tests; opens latest screenshots after |
| `scripts/test clean-state [config.yaml]` | API-only test data cleanup (hosts + maps + orphan automap images); auto-mode-safe; no Docker actions |
| `scripts/stack up [--tests]` | bring up demo (8080) or with `--tests` the tests (8081) stack; idempotent |
| `scripts/stack down [--tests]` | stop the chosen stack; idempotent |
| `scripts/stack status` | print state of both stacks |
| `scripts/stack reset [--tests]` | down + up (drops volumes) |
| `scripts/demo [args]` | end-to-end demo on 8080 (uses demo stack); see `scripts/demo --help` |
| `scripts/visual-diff` | SSIM regression diff: compare `latest/` screenshots vs `golden/`; `--update` rebaselines |
| `scripts/regen-calibration-baseline` | Regenerate `tests/integration/calibration/baseline.json` after intentional weight changes; run when `test_baseline_drift.py` fails by design |
| `scripts/regen-scoring-knobs-doc` | Regenerate auto-managed sensitivity sections in `docs/scoring-knobs.md` from canonical fixture sweeps; updates `<!-- BEGIN/END AUTO-GENERATED -->` blocks |
| `scripts/scoring-correlation` | Compute Pearson correlation matrix between calibration knobs across canonical fixtures (M2 observability); outputs analytical Markdown report |

### Demo vs tests stacks

Two physical Zabbix Docker stacks, separated by port and compose project
name so they never collide:

- **Demo stack** — port `8080`, project `zabbix-automap-demo`, compose
  file `docker-compose.demo.yml`. Owned by humans (UI inspection,
  `scripts/demo` runs).
- **Tests stack** — port `8081`, project `zabbix-automap-tests`, compose
  file `docker-compose.test.yml`. Owned by the pytest fixture
  `tests/integration/conftest.py::zabbix_stack`. The fixture is
  cooperative: if 8081 is already healthy at session start, it reuses
  and does NOT tear down at session end; otherwise it brings up + tears
  down (CI clean state).

Local fast loop: `scripts/stack up --tests` once → `scripts/test
integration` reruns at near-zero cost (no cold-start). CI: just
`scripts/test integration` (fixture handles full lifecycle).

### Cleanup hierarchy

Two ways to wipe test state:

- **`scripts/test clean-state`** — pure-API, deletes only test-tagged
  hosts, marker-described maps, and orphan `Automap_*` images.
  Idempotent. Safe under auto mode and on shared infrastructure
  because it never touches Docker volumes.
- **`scripts/stack reset --tests`** — destructive. Drops Docker
  volumes and recreates the DB from scratch. Required only when DB
  schema changes; needs explicit human approval in auto mode.

For everyday test cycling, `clean-state` is the right tool.

## Project Commands (raw)

```bash
# Inner-loop verify (run after every change, ~10s)
scripts/qa quick

# Auto-fix lint + format
scripts/qa fix

# Full QA gate before push/merge
scripts/qa

# Tests
scripts/test unit                  # unit-only, no Docker
scripts/test integration           # integration tests on 8081
scripts/test visual                # visual playwright on 8081 + screenshots

# Stacks
scripts/stack up                   # demo stack (8080) for human inspection
scripts/stack up --tests           # tests stack (8081) for fast pytest reruns
scripts/stack status               # both stacks at once
scripts/stack down [--tests]
scripts/stack reset [--tests]      # down + up (drops volumes)

# End-to-end demo (manages its own stack)
scripts/demo

# Pipeline (run directly via the Python CLI when you want manual control)
.venv/bin/zabbix-automap map --config config.yaml
.venv/bin/zabbix-automap generate --config config.yaml
.venv/bin/zabbix-automap metrics --config config.yaml --snapshot
.venv/bin/zabbix-automap generate --config config.yaml --cleanup --yes

# Validate config without touching Zabbix (renders in-memory, prints summary)
.venv/bin/zabbix-automap map --config my-config.yaml --dry-run
# Machine-readable output (for tooling/CI)
.venv/bin/zabbix-automap map --config my-config.yaml --dry-run --json
```

## Configuration

`config.example.yaml` is the canonical reference. Every section is a pydantic model
in `src/zabbix_automap/config/`.

| Section | Schema | Purpose |
|---|---|---|
| `source` | `SourceConfig` | Monitoring backend selection + connection. `type: zabbix` selects `ZabbixMonitoringSource` from the `SOURCES` registry. Token-first auth (`api_token` overrides `user`/`password`). Optional `host_filter_tag` (e.g. `"automap."`) filters out hosts without a matching tag prefix — use this to suppress the bundled Zabbix upstream host on test stacks, or any unmanaged hosts in production. |
| `renderer` | `RendererConfig` | Map renderer backend (`type: zabbix_sysmap`) plus `automap_name_prefix` and `automap_description_marker` (the marker that makes cleanup safe). |
| `enrichment` | `EnrichmentConfig` | Per-field resolver chains. Each resolver tries its `sources` in order until one returns a value (`multi: true` collects all values). Source types: `inventory_field`, `tag_namespace`, `macro`, `host_group`, `subnet_rule`, `hostname_pattern`, `yaml_override`, `default`. |
| `topology` | `RulesConfig` | Ordered list of topology rules to run. Engine sorts by registered `rule.priority`, so list order is informational. `enabled: false` skips a rule without removing it. |
| `topology_spec` | `TopologySpec` (optional) | Declarative test topology consumed by the `generate` command. Tree of `clients → cities → blocks` matching `TopologyPrimitive` types. |
| `render_policy` | `RenderPolicyConfig` | Visual rules (icons, colors, label templates). Empty `{}` = built-in defaults. |
| `output` | `OutputConfig` | Three independent toggles: `per_client_maps`, `admin_overview`, `unscoped_map`. `per_scope_layout_search` accepts inline overrides or a `variants:` list. Each variant may set `canvas_strategy: fit_to_content \| fit_to_screen` (M1 override) to pin the canvas strategy for that variant regardless of scope/is_variant defaults. |

### topology_spec block types (generator vocabulary)

| `type` | Key fields | Creates |
|---|---|---|
| `router` | `index` (default 0), `peer_cities`, `os_type` (`linux`/`snmp`, default `linux`), `networks` | Router host; sets `{$AUTOMAP_PEER}` / `{$AUTOMAP_PEER_2}` … |
| `hypervisor_cluster` | `mode` (`small`/`large`/`shared`), `vms_per_subnet`, `subnet_count`, `internet_facing_vms`, `hypervisor_count` | Hypervisor + N VMs per subnet |
| `server_group` | `count`, `role`, `addressing` (`public`/`private`, default `public`), `vpn_localnet` | N server hosts. `addressing=public` allocates from `203.0.113.0/24` (TEST-NET-3) and creates a city-level `:edge` Internet cloud link; `addressing=private` keeps `10.99.99.x` for legacy rack scenarios. `vpn_localnet=<segment>` adds a dashed link to the matching localnet cloud (or serving router fallback). When `count > 1`, hosts are grouped in a `Dedicated <Role>s` container. |

Adding a new primitive type requires: (1) extend the `TopologyPrimitive` union in
`contracts/primitives.py`, (2) add a matching `PrimitiveFactory` to
`generator/factories/` and register it in `FACTORIES`, (3) add a matching
`TopologyRule` to `topology/rules/` and register it in `RULES`. See `docs/plugins.md`
for the full author guide.

### Internet cloud model

Every city has at most two consolidated Internet clouds (rule
`internet.clouds`):

- `internet:<city>:wan` — single cloud terminus for **all** routers in the
  city. Each router→cloud link carries bandwidth metric labels
  (`net.if.in[...]` / `net.if.out[...]`) populated by the
  `metric_stamping` rule using items prefetched in `Pipeline.run`.
- `internet:<city>:edge` — single cloud terminus for **all** non-router
  internet-facing hosts (hypervisors, internet-facing VMs by
  `extras.internet_facing=true`, `addressing=public` servers). Anchored at
  the city's left edge via `geometry_hint='left-edge'` so its links don't
  cross the layout.

The two clouds are independent terminals — no inter-cloud link.

### Localnet cloud threshold

`localnet.placement` creates a `localnet:<container>` cloud only when the
subnet has 2+ hosts. With one host, the host's existing direct link to its
serving router is sufficient; introducing a cloud would just add noise.
The same threshold drives the `vpn_localnet_links` target choice: 2+
hosts → cloud target, 1 host → router target.

## Design Decisions

- **Layered pipeline with typed contracts.** Every layer has a typed input and a
  typed output, all defined in `contracts/`. mypy strict catches mismatches at
  build time.
- **Adapter Pattern for monitoring + render.** `MonitoringSource` and `MapRenderer`
  Protocols allow future backends (e.g. Prometheus, Grafana) without core changes.
  The `SOURCES` and `RENDERERS` registries select the backend from
  `config.source.type` / `config.renderer.type`.
- **Plugin-first extensibility.** Nine plugin Protocols define the
  extension surface: `TopologyRule`, `PrimitiveFactory`,
  `MonitoringSource`, `MapRenderer`, `EdgeRouter`, `LayoutSearchStrategy`,
  `LayoutAlgorithm`, `MetadataSource`, and `Calibrator`. Six of them
  live in central registries — `RULES`, `FACTORIES`, `SOURCES`,
  `RENDERERS`, `ROUTERS`, `SEARCHES` — and adding a plugin is one new
  file plus a one-line registration. `MetadataSource` is the exception:
  there is no `METADATA_SOURCES` registry; the discriminated dispatch
  table lives in `Pipeline._make_metadata_source`. `LayoutAlgorithm`
  and `Calibrator` are wired by config / CLI selection. See
  `docs/plugins.md`.
- **NO suppressions.** `# type: ignore`, `# noqa`, `# pylint: disable`, `# nosec`,
  `# pragma: no cover` are all forbidden in source code (`src/`). If a tool
  complains, fix the underlying issue or update the rule globally in
  `pyproject.toml`. The only `[[tool.mypy.overrides]]` blocks present are for
  stub-less third-party libraries (`skopt`, `skimage`, `tifffile`); test code
  is held to the same strict typing rules as `src/`.
- **Provenance is foundational.** Every `ResolvedField` carries `(source,
  confidence, detail)`. Every `HierarchyNode` and `TopologyLink` carries
  `applied_rules`. This is the foundation for future `doctor`/`explain` commands.
- **Round-trip parity.** Generator factories tag every host with
  `automap.primitive=<type>`. Builder rules detect those patterns. Round-trip
  tests (`tests/unit/test_round_trip.py`) guarantee the contract: what the
  generator creates the builder must reconstruct.
- **Single visual reality.** `RenderPolicy` provides one consistent rendering
  style across per-client, admin, and unscoped maps so users see the same icons
  / colors / labels regardless of scope.
- **Idempotent maps.** `automap_marker` lives in the description of every
  generated map; `MapRenderer.cleanup(marker)` only deletes maps carrying the
  marker. Re-running `map` updates existing maps in place.
- **Adaptive layout.** `AdaptiveLayoutAlgorithm` picks the largest Zabbix icon
  size (24–128 px) that avoids overlap, then scales to fill the canvas (scale
  may exceed 1.0 for small topologies). Other layout algorithms can be plugged
  in via the `LayoutAlgorithm` Protocol.
- **`lane_strategy` is iterated by the search loop.** Both `dense` and
  `reserved` are first-class layout strategies. `StagedSearchStrategy`
  enumerates both in its anchor stage; `SmartSearchStrategy`'s
  perturbation may swap between them. The search-loop pair-validity
  filter ensures `(dense, lane_track)` is never proposed.
- **Routing strategies share a single fallback contract.** On routing
  failure (no path, no free slot), the strategy leaves the link
  unchanged and emits a warning. Hard preconditions raise
  `RoutingPreconditionError`.
- **Search budget is `Optional` in the Protocol.** NoSearch accepts
  `None` (single-shot, ignores budget); Staged/Smart raise on `None`.
- **Token-first auth.** `api_token` takes priority over `user`/`password` if
  both are set.
- **Pareto-aware scoring as observability.** `GeometryScorer` returns a
  4-axis `ObjectiveVector` alongside the scalar score; `objectives.total()
  == score` by construction. The search loop continues to use the scalar
  for acceptance, plateau, and winner selection. `SearchResult.pareto_front`
  is computed from history at end-of-search and surfaced in the `explain`
  output. Replacing scalar acceptance with dominance-driven search is a
  deferred evolutionary path documented in `docs/architecture.md`.
- **Calibration is a first-class CLI subsystem.**
  `src/zabbix_automap/calibration/` exposes a `zabbix-automap calibrate`
  command with three optimizers (`random`, `grid`, `bayesian` via
  `scikit-optimize`). The runner consumes `SearchResult.pareto_front`
  from sub-project 2 to detect weight pathologies via
  `CalibrationObjective`'s `pareto_collapse_penalty` and
  `axis_collapse_penalty`. An opt-in Playwright validator
  (`tests/integration/calibration/test_validation_harness.py`)
  cross-checks the in-memory `ScoringGeometry` against the rendered DOM.
  The legacy `tests/integration/calibration/run_*.py` scripts and
  `measure_score.py` were removed in favour of this subsystem.
- **Adaptive heuristics, per-link routing.** `HybridRoutingStrategy`
  classifies each link (`SHORT_LOCAL` ≤ 200 px same-container vs
  `LONG_CROSS_CONTAINER`) and dispatches `gap_fill` or `astar` per-link
  via `EdgeRouter.route_subset(layout, links)` (registered as
  `"hybrid"` in `zabbix_automap.routing.ROUTERS`). Cluster-aware aspect
  penalty (`ScoreWeights.cluster_aspect_penalty` +
  `Metrics.cluster_aspect_deviation_sum`) folds into the existing
  `canvas_fit` axis, preserving the 4-axis `ObjectiveVector` contract.
  `WeightSearchSpace` covers 14 calibratable weight dimensions
  (`ScoreWeights` has 18 fields total: 14 scoring multipliers calibrated
  by the search + 4 metric tolerances/thresholds that stay fixed); these
  feed the 4-axis `ObjectiveVector` (link_clarity, label_clarity,
  container_respect, canvas_fit). Density-seeded `astar_cell_size_ratio`
  was prototyped and rejected — Stage 2 search already iterates the
  `(8, 16)` choices empirically and Stage 1's static seed is sufficient
  in practice.

## Testing Conventions

- **Unit tests (~85% of total, no Docker).** Live in `tests/unit/`, mirror the
  source layout. Mock at the **adapter boundary** (`MonitoringSource`,
  `MapRenderer`) using `FakeMonitoringSource` from `sources/_testing.py` and
  capturing renderer fakes — never deep inside `topology/`, `layout/`, or
  `render_policy/`.
- **Integration tests (~15-20).** Live in `tests/integration/`, spin up a
  Zabbix 7.x Docker stack automatically. Verify the live API contract.
- **Visual integration tests.** `tests/integration/test_visual.py` uses
  Playwright (Chromium) + DOM geometry assertions. This is the gold standard for
  "did the map come out right". Screenshots saved to
  `tests/integration/screenshots/` for manual inspection.
- **Round-trip tests.** `tests/unit/test_round_trip.py` runs generator factories
  → builder rules to catch drift between the tag patterns factories write and
  the patterns rules expect.
- **Property tests.** Layout invariants (no-overlap, children-within-parent) are
  expressed as Hypothesis properties in `tests/unit/layout/`.
- **Per-rule + per-source unit tests.** Every file in `topology/rules/` and
  `enrichment/sources/` has a matching test file.

## Debugging visual quality

When a visual test fails or a screenshot looks wrong:

1. **`doctor`**: `.venv/bin/zabbix-automap doctor <fixture.yaml>` — outputs heuristic warnings + suggested knobs to adjust.
2. **`explain`**: `.venv/bin/zabbix-automap explain <fixture.yaml> [--map <name>]` — full per-map breakdown showing which scoring axis dominates and which weights × metrics contribute most.
3. **`--what-if`**: `.venv/bin/zabbix-automap explain <fixture> --what-if "aspect_penalty=400000"` — dry-run with override, no recalibration needed.
4. **`sensitivity`**: `.venv/bin/zabbix-automap sensitivity <fixture>` — perturbs each knob ±50%, ranks by impact.
5. **Witnesses**: `tests/integration/calibration/test_visual_witnesses.py` are hard property tests; if a witness fails, you know which class of regression.

Reference: [docs/observability.md](docs/observability.md) for full workflow.
Knob cheatsheet: [docs/scoring-knobs.md](docs/scoring-knobs.md).

**Hard error metrics** (Phase G, should be 0 in healthy layouts):
- `child_overflow_penalty` — child containers placed past parent bounds
- `host_outside_container_penalty` — hosts/clouds outside any container
- `scale_floor_penalty` — layout scale < 0.5 (icons overlap padding; canvas too small)

If `doctor` flags any of these as ERROR, treat as a regression first; only adjust the knob as a last resort. The witness tests in `test_visual_witnesses.py` pin these as zero for canonical fixtures.

**Adding a new ScoreWeight is a multi-step process** — see `docs/observability.md` ("Adding a new ScoreWeight"). The CI `test_knob_registry_matches_axis_names` parity test fails if you forget the registry update.

Never spelunk through `git log -S "weight"` looking for the right knob. Use these tools.

**SSIM visual regression check (Phase L2):**
After visual tests run, compare against golden screenshots:

```bash
scripts/visual-diff                 # exits non-zero if any regression
scripts/visual-diff --update        # rebaseline (copy latest/ → golden/)
scripts/visual-diff --filter admin  # check only matching files
```

Goldens live in `tests/integration/screenshots/golden/` (gitignored — bootstrap on first checkout by running visual tests then `scripts/visual-diff --update`). This is OPT-IN: not wired into `scripts/qa`. The diff overlay is grayscale: dark = same, bright = different.

**Phase H notes**: `_segment_in_rect_pixels` uses segment-length-inside-rect (not bbox of clipped segment). All overlap raw metrics dropped 100-1000x in this phase. Calibration weights remain at pre-H1 defaults — proportions stay healthy because all overlap metrics scaled together. H2: multivariant scopes now use `fit_to_screen` so each variant's configured canvas is honoured (office/ultrawide/wall produce distinct layouts).
