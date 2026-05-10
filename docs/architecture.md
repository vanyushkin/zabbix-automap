# Architecture

## Goal

`zabbix-automap` is a layered, plugin-extensible pipeline that turns host metadata
in a monitoring system into rendered network maps. The layered design lets us swap
the monitoring backend, the topology rules, the layout algorithm, the visual
policy, and the render target independently — each is a small, well-typed plugin
behind a Protocol.

## The pipeline

```
YAML config
    │
    ▼
┌──────────────────────┐
│  config/             │  pydantic schemas → AppConfig
└──────────┬───────────┘
           │ AppConfig
           ▼
┌──────────────────────┐
│  sources/            │  MonitoringSource adapter (e.g. Zabbix API)
│                      │  → list[RawHostFacts]
└──────────┬───────────┘
           │ list[RawHostFacts]
           ▼
┌──────────────────────┐
│  enrichment/         │  Per-field resolver chains over MetadataSource
│                      │  plugins → list[EnrichedHost] (with provenance)
└──────────┬───────────┘
           │ list[EnrichedHost]
           ▼
┌──────────────────────┐
│  client_scope.py     │  Filter by client for per-tenant maps
└──────────┬───────────┘
           │ list[EnrichedHost] (scoped)
           ▼
┌──────────────────────┐
│  topology/           │  TopologyEngine runs registered TopologyRule
│                      │  plugins in priority order → TopologyTree
└──────────┬───────────┘
           │ TopologyTree
           ▼
┌──────────────────────┐
│  layout/             │  LayoutAlgorithm computes geometry
│                      │  → LayoutResult
└──────────┬───────────┘
           │ LayoutResult
           ▼
┌──────────────────────┐
│  routing/            │  EdgeRouter inserts WAYPOINT nodes to bend
│                      │  links + place link labels (mutates tree)
└──────────┬───────────┘
           │ LayoutResult (waypoints injected)
           ▼
┌──────────────────────┐
│  render_policy/      │  Decide visuals from matchers + templates
│                      │  → RenderPlan
└──────────┬───────────┘
           │ RenderPlan
           ▼
┌──────────────────────┐
│  renderers/          │  MapRenderer adapter (Zabbix sysmap)
│                      │  → RenderedMap
└──────────────────────┘
```

`Pipeline` (`src/zabbix_automap/pipeline.py`) is the only orchestrator. The CLI
constructs `Pipeline(cfg, zapi=...)` and calls `.run()`. Tests construct it with
`source=FakeMonitoringSource(...)` and `renderer=CapturingMapRenderer(...)` for
hermetic, no-Docker coverage.

## Layer responsibilities

| Layer | Input | Output | Plugin Protocol |
|---|---|---|---|
| `sources/` | `HostQuery` | `list[RawHostFacts]` | `MonitoringSource` |
| `enrichment/` | `list[RawHostFacts]` | `list[EnrichedHost]` | `MetadataSource` (per-field, chained) |
| `client_scope.py` | `list[EnrichedHost]` + client name | filtered `list[EnrichedHost]` | — (stateless) |
| `topology/` | `list[EnrichedHost]` | `TopologyTree` | `TopologyRule` (n rules, priority-ordered) |
| `layout/` | `TopologyTree` + `RendererCapabilities` | `LayoutResult` | `LayoutAlgorithm` |
| `routing/` | `LayoutResult` | `LayoutResult` (waypoints injected) | `EdgeRouter` |
| `render_policy/` | `LayoutResult` + matchers | `RenderPlan` | — (data-driven via config) |
| `renderers/` | `RenderPlan` | `RenderedMap` | `MapRenderer` |

Every input/output above is a frozen `@dataclass` or pydantic model defined in
`src/zabbix_automap/contracts/`. Layer boundaries are statically checked by mypy
in strict mode.

## Cross-cutting concerns

### Topology vocabulary

`contracts/primitives.py` defines a small declarative vocabulary
(`RouterPrimitive`, `HypervisorClusterPrimitive`, `ServerGroupPrimitive`) shared
by both ends of the system:

- **Generator side.** `PrimitiveFactory` plugins consume a primitive and create
  matching hosts in the monitoring system, tagging them with
  `automap.primitive=<type>`.
- **Builder side.** `TopologyRule` plugins detect those tag patterns in
  `EnrichedHost` lists and reconstruct the topology tree.

This shared vocabulary is what makes the round-trip property tests possible
(`tests/unit/test_round_trip.py`): if the generator creates a topology and the
builder reconstructs it, the two must agree on the vocabulary.

### Provenance

Every resolved field, every node, and every link carries `applied_rules` /
`source` / `confidence`. Nothing in the tree is anonymous. This is the
foundation for future `doctor` / `explain` CLI commands.

### Client scope

`ClientScope` is a tiny stateless filter applied between enrichment and the
topology engine. The same enriched-host list is filtered three ways:

- per-discovered-client → produces one map per tenant;
- admin-overview → no filtering, every host;
- unscoped → no filtering, single global map (legacy parity).

This is the only multi-tenancy primitive; the topology engine and everything
after it are tenant-agnostic.

## Plugin extension points

Seven plugin Protocols, each in its own registry. New plugins are typically a
single file plus a one-line registration in the registry.

| Protocol | Where defined | Registry | What you build |
|---|---|---|---|
| `MonitoringSource` | `sources/base.py` | `sources/__init__.py::SOURCES` | Adapter to a monitoring system (Zabbix, future Prometheus, …). Bulk-fetch `RawHostFacts`, batched item lookup, macro resolution. |
| `MetadataSource` | `enrichment/sources/base.py` | `enrichment/sources/__init__.py::METADATA_SOURCES` | Resolver for one semantic field from one mechanism (inventory field, tag, macro, host group, subnet rule, hostname pattern, YAML override, default). |
| `TopologyRule` | `topology/rules/base.py` | `topology/rules/__init__.py::RULES` | Mutates the `TopologyTree` via the high-level `TopologyContext` DSL. Each rule has a unique name, a priority, and a pydantic Params model. |
| `LayoutAlgorithm` | `layout/base.py` | (constructed by `Pipeline`; no central registry yet — `AdaptiveLayoutAlgorithm` is the only built-in) | Computes geometry for a `TopologyTree` against a renderer's capabilities. |
| `EdgeRouter` | `routing/base.py` | `routing/__init__.py::ROUTERS` | Mutates a `LayoutResult` to insert `NodeType.WAYPOINT` nodes that bend links around obstacles and pin link labels. Three built-ins: `LaneTrackStrategy` (admin/unscoped, ≤ `output.astar_host_threshold` hosts — reserved row/col lanes), `GapFillStrategy` (per-client — bitmap free-zone search), and `AStarRoutingStrategy` (admin/unscoped, > threshold — 4-connected stdlib A* with bend & crossing penalties + greedy multi-link ordering). |
| `MapRenderer` | `renderers/base.py` | `renderers/__init__.py::RENDERERS` | Translates a `RenderPlan` into target-system API calls. Idempotent via `automap_marker`. Implements `cleanup(marker)`. |
| `PrimitiveFactory` | `generator/factories/base.py` | `generator/factories/__init__.py::FACTORIES` | Generator-side: turn a `TopologyPrimitive` into hosts in the monitoring system, tagged for round-trip detection. |

See `docs/plugins.md` for full authoring examples for the five most common
plugin types.

## Where things live

```
src/zabbix_automap/
├── pipeline.py                  # Pipeline orchestrator (entry point for the CLI)
├── main.py                      # typer CLI (map / generate / metrics)
├── client_scope.py              # ClientScope multi-tenant filter
├── contracts/                   # ALL typed dataclasses + pydantic models
│   ├── facts.py                 #   RawHostFacts, HostInterface, HostItem
│   ├── enriched.py              #   EnrichedHost, ResolvedField
│   ├── topology.py              #   HierarchyNode, NodeMetadata, TopologyLink, TopologyTree
│   ├── layout.py                #   LayoutResult, Geometry
│   ├── lanes.py                 #   LaneGrid (reserved row/col lanes for routing)
│   ├── scoring.py               #   CanvasTarget, GeometryScore, scoring-related contracts
│   ├── search.py                #   SearchBudget, SearchResult (layout-search outputs)
│   ├── render.py                #   RenderPlan, RenderedMap, *Visual, CleanupReport
│   └── primitives.py            #   RouterPrimitive, HypervisorClusterPrimitive, ServerGroupPrimitive
├── config/                      # pydantic schemas for AppConfig + sub-configs
├── sources/                     # MonitoringSource Protocol + Zabbix adapter
│   ├── base.py
│   ├── zabbix.py                #   ZabbixMonitoringSource
│   ├── wan_items.py             #   WAN interface item resolver (uplink)
│   ├── router_lan_items.py      #   LAN interface item resolver (downlink)
│   ├── host_traffic_items.py    #   per-host eth0 item resolver
│   ├── vpn_traffic_items.py     #   VPN tunnel item resolver
│   └── _testing.py              #   FakeMonitoringSource (no Docker)
├── enrichment/
│   ├── pipeline.py              #   EnrichmentPipeline
│   ├── resolver.py              #   FieldResolver (chained MetadataSources)
│   └── sources/                 #   MetadataSource implementations
├── client_scope.py              # ClientScope multi-tenant filter
├── topology/
│   ├── engine.py                #   TopologyEngine (priority-ordered rules)
│   ├── context.py               #   TopologyContext (the rule DSL)
│   ├── lca.py                   #   finalize_links / prune_empty_containers
│   ├── declarative.py           #   declarative-mode tree from TopologySpec
│   └── rules/                   #   TopologyRule implementations (12 built-in)
├── layout/
│   ├── base.py                  #   LayoutAlgorithm Protocol
│   ├── adaptive.py              #   AdaptiveLayoutAlgorithm
│   ├── scoring.py               #   GeometryScorer (used by layout/search)
│   ├── scoring_builder.py       #   builders for scoring inputs
│   └── search/                  #   LayoutSearchStrategy plugins
│       ├── base.py              #     Protocol + SEARCHES registry
│       ├── no_search.py         #     NoSearchStrategy (single-shot default)
│       ├── staged.py            #     StagedSearchStrategy (deterministic 2-stage)
│       └── smart.py             #     SmartSearchStrategy (anneal-lite warm-start)
├── routing/
│   ├── base.py                  #   EdgeRouter Protocol + ROUTERS registry
│   ├── _bitmap.py               #   shared bitmap obstacle helper
│   ├── _grid.py                 #   pure grid-coord helpers (cells, neighbors, bend detection)
│   ├── _cache.py                #   per-run obstacle/path caches
│   ├── _label_relocate.py       #   label relocation helper for crowded waypoints
│   ├── lane_track.py            #   LaneTrackStrategy (reserved-lane Manhattan)
│   ├── gap_fill.py              #   GapFillStrategy (free-zone bitmap search)
│   └── astar.py                 #   AStarRoutingStrategy (4-connected A* + greedy multi-link)
├── render_policy/
│   ├── policy.py                #   RenderPolicy (build_plan)
│   ├── matchers.py              #   ElementMatcher, LinkMatcher
│   ├── templating.py            #   safe label templating
│   └── defaults.py              #   built-in policy
├── renderers/
│   ├── base.py                  #   MapRenderer Protocol
│   ├── zabbix_sysmap.py         #   ZabbixSysmapRenderer
│   ├── _assets.py               #   image upload + automap_marker plumbing
│   ├── escaping.py              #   sysmap-name / label escaping
│   └── _testing.py              #   CapturingMapRenderer (no Docker)
├── generator/
│   ├── orchestrator.py          #   TopologyGenerator (drives factories)
│   ├── host_writer.py           #   MonitoringHostWriter Protocol
│   ├── zabbix_host_writer.py    #   ZabbixHostWriter
│   ├── factories/               #   PrimitiveFactory implementations
│   ├── metrics/                 #   Synthetic metrics pusher (pusher / scenario / schema / template_manager)
│   └── templates/               #   Bundled YAML templates + import logic
└── cleanup/
    ├── automap_cleanup.py       #   Safe map + host cleanup
    └── data.py                  #   API-only test-data cleanup (clean-test-state)
```

Tests mirror this structure under `tests/unit/`. Integration tests live in
`tests/integration/` (Docker-managed).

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

### Geometry hints

`NodeMetadata.geometry_hint` is a typed `Literal` with four values that
let topology rules direct layout placement:

| Hint | Producer | Meaning |
|---|---|---|
| `"bottom"` | (legacy gateway path) | Place at the bottom edge of the parent |
| `"left-edge"` | `internet_clouds` rule (city-edge cloud) | Anchor at the city's left edge |
| `"right-edge"` | `internet_clouds` rule (WAN cloud) | Anchor at the city's right edge |
| `"right"` | `initial_placement` rule (gateway role) | Place at the right of its parent |

Producers are type-checked; mypy strict catches typos at the rule level.

## Internet cloud model (post 2026-05)

The first iteration of `internet.clouds` produced one cloud per
internet-facing host, leading to large maps with many duplicated icons. The
current rule consolidates these to **at most two clouds per city**:

- `internet:<city>:wan` — bandwidth-labelled router uplink terminus.
- `internet:<city>:edge` — non-router internet exposure terminus, anchored
  at the city's left column.

The two clouds are independent (no inter-cloud link). Routers attach to
`:wan`, hypervisors and internet-facing servers attach to `:edge`. Layout
uses `geometry_hint="left-edge"` to keep `:edge` in the city's first
column so its links don't cross other producers.

## Edge routing (post-layout link-bend pass)

Zabbix sysmaps draw every link as a single straight segment between two
selements. With the unconstrained adaptive layout this produces label
collisions on dense maps (a label landing on top of a hypervisor icon, two
labels stacking on the midpoint of overlapping links) and unavoidable
crossings between long-range links (router→VPN, router→peer-router) and
short-range ones (host→host inside a container).

`routing/` is a pluggable pipeline stage that runs after `layout/` and
before `render_policy/`. An `EdgeRouter` mutates the existing
`HierarchyTree` in place: for any link that would benefit, it inserts one
or more `NodeType.WAYPOINT` nodes (synthetic, label-less host-shaped
elements) and replaces the original link with a multi-segment polyline
through those waypoints. A waypoint can also carry the link's label,
shifting the label off-collision while the dashed/colored segments
preserve the visual chain.

Three strategies ship out of the box and are selected per render scope by
`Pipeline`:

- **`LaneTrackStrategy`** — admin overview + unscoped maps with
  ≤ `output.astar_host_threshold` hosts. Consumes the `LaneGrid` emitted
  by `AdaptiveLayoutAlgorithm` when configured with
  `lane_strategy="reserved"`: row/col gaps are widened so every container
  perimeter is bordered by a free lane, and waypoints snap to the
  midpoints of those lanes for crisp Manhattan polylines. Works best on
  maps where the router-mesh dominates and lane reservation is
  affordable.

- **`GapFillStrategy`** — per-client maps. Walks the rendered geometry as
  a bitmap, scanning for free zones large enough to host a label
  waypoint. No lane reservation needed: dense per-client maps already
  have idiosyncratic free space wherever the user's footprint stops, and
  reserved lanes would just shrink the icons. The strategy gracefully
  degrades to "no waypoint, straight link" when no free zone is found.

- **`AStarRoutingStrategy`** — admin overview + unscoped maps over
  `output.astar_host_threshold`. 4-connected stdlib A* over a coarse grid
  with bend and crossing penalties, plus greedy multi-link ordering so
  long-range edges are routed before short-range ones. Used when the
  reserved-lane budget runs out on dense maps.

All three strategies inherit a single bitmap-obstacle helper
(`routing/_bitmap.py`) so they agree on what counts as a collision. The
renderer (`renderers/zabbix_sysmap.py`) handles waypoint elements by
uploading a transparent `Automap_Waypoint` PNG once per session and using
Zabbix's `label_location` field to anchor the migrated label, keeping the
sysmap valid against the existing API contract.

### Lane strategies

`AdaptiveLayoutAlgorithm` supports two complementary strategies for placing
elements within container regions:

- **`dense`** — packs elements as tightly as possible, leaving no reserved
  gaps between rows or columns. Preferred for admin/unscoped maps where
  visual density and overall aesthetic dominate over per-link clarity.
- **`reserved`** — leaves row and column gaps wide enough for orthogonal
  routing waypoints to thread through. Required for the `lane_track` routing
  strategy; preferred for per-client maps where label clarity dominates.

Both strategies are first-class — the layout-search loop (Staged, Smart)
iterates over both as part of the candidate space.

**Routing-strategy compatibility:**

| Routing | `lane_strategy="dense"` | `lane_strategy="reserved"` |
|---|---|---|
| `astar` | ✓ | ✓ |
| `gap_fill` | ✓ | ✓ |
| `lane_track` | ✗ (raises `RoutingPreconditionError`) | ✓ |

The search loop filters out `(dense, lane_track)` so this combination
never appears in candidate enumeration. A power-user constructing
`LaneTrackStrategy().route(layout)` directly on a dense layout receives
`RoutingPreconditionError`.

The reserved-lane infrastructure lives in `src/zabbix_automap/layout/lanes.py`
as standalone functions; `AdaptiveLayoutAlgorithm.compute()` delegates to it
when `lane_strategy='reserved'`.

`compute()` keeps its input tree untouched via a defensive `copy.deepcopy`
at the top of the method (`adaptive.py`); the contract is asserted by
`tests/unit/layout/test_compute_no_mutation.py`. A full functional-update
rewrite to drop the copy is deferred — the test guards the contract
regardless of mechanism.

### Routing fallback contract

All three routing strategies (AStar, LaneTrack, GapFill) implement a
single fallback semantics:

- If a link cannot be routed (no path, no free label slot), the strategy
  leaves the link unchanged in the output and emits `logger.warning`.
- Downstream the Zabbix sysmap renderer draws a plain straight line for
  unmodified links, surfacing the failure mode visually.
- If a hard precondition is violated (e.g. LaneTrack on a layout without
  a `lane_grid`), the strategy raises `RoutingPreconditionError`. The
  production search loop never invokes a strategy with an unsupported
  layout.

Earlier versions had three different fallback behaviours (skip vs.
degraded waypoint at midpoint vs. degraded waypoint at src). Foundation
cleanup unified them on the skip-and-warn path because degraded waypoints
visually masked the underlying density problem.

## Metric stamping (pre-fetch pattern)

`metric_stamping` is a pure-data topology rule: it does not call
`MonitoringSource`. Instead, `Pipeline.run` prefetches **two** ItemRef
pairs per router and stores them in `EnrichedHost.extras` as
`ResolvedField[object]` (each `.value` is a `tuple[ItemRef, ItemRef]`):

- `extras['wan_items']` — uplink interface, populated by
  `_prefetch_wan_items` and stamped on `host:<id> → internet:<city>:wan`.
- `extras['router_lan_items']` — downlink interface, populated by
  `_prefetch_router_lan_items` and stamped on every
  `host:<id> → localnet:*` link the router serves. Routers exist only at
  the city level; `router.subnet_references` draws the link to a private
  hypervisor subnet's localnet directly from the city-level router (no
  reference duplicate inside the subnet container).

A separate `extras['host_traffic_items']` holds the eth0 pair for
non-router hosts; `host_metric_stamping` lifts those refs onto the
source-host icon label so one-hop NODE-placement links don't compete
for screen real estate. VPN-tagged servers also gain
`extras['vpn_traffic_items']` (tunnel interface) which
`vpn_localnet_links` stamps on the dashed link.

This layout keeps rules I/O-free (testable with no FakeMonitoringSource)
and restricts network calls to the pipeline orchestration layer.

### Interface-key resolution

All four resolvers (`sources/wan_items.py`, `sources/router_lan_items.py`,
`sources/host_traffic_items.py`, `sources/vpn_traffic_items.py`) share the
same shape: an operator-facing `{$AUTOMAP_*_IF}` macro chain wins; on
miss, the resolver consults `inventory.os` and falls back to a per-OS
default. Returned keys are **always** agent-style
`net.if.in[<iface>] / net.if.out[<iface>]` — bundled synthetic templates
and the test pusher both publish under this pattern, regardless of OS.

| Resolver | Macro | `inventory.os` cue → default |
|---|---|---|
| `wan_items` | `{$AUTOMAP_WAN_IF}` | `windows*` → `Ethernet0`; `*network*` → `ether1`; else `eth0` |
| `router_lan_items` | `{$AUTOMAP_LAN_IF}` | `windows*` → `Ethernet1`; `*network*` → `ether2`; else `eth1` |
| `host_traffic_items` | `{$AUTOMAP_HOST_IF}` then `{$AUTOMAP_LAN_IF}` | `windows*` → `Ethernet0`; group has `MikroTik` → `ether1`; else `eth0` |
| `vpn_traffic_items` | `{$AUTOMAP_VPN_IF}` | `windows*` → `Tunnel0`; else `tun0` |

Real-world MikroTik shops storing traffic under `ifHCInOctets[…]` need a
calculated/aggregate item republished under the agent-style key. This is
a one-line operator step rather than a divergent SNMP path the resolvers
would have to maintain forever.

## Pareto-aware scoring (observability layer)

`GeometryScorer.score()` returns three values: the scalar `score: float`
(unchanged contract), a `Metrics` dataclass (per-metric raw values), and
an `ObjectiveVector` — a 4-axis decomposition of the same scalar:

| Axis                | Components                                                               |
|---------------------|--------------------------------------------------------------------------|
| `link_clarity`      | `weights.crossings × crossings + weights.edge_overlap × edge_overlap_px` |
| `label_clarity`     | `weights.label_overlap × label_overlap_px + weights.container_label_overlap × container_label_overlap_px` |
| `container_respect` | `weights.container_border_cross × container_border_crossings`            |
| `canvas_fit`        | `weights.aspect_penalty × aspect_deviation + weights.canvas_growth × canvas_growth_over_budget` |

**Math identity:** `objectives.total() == score` for every candidate. The
grouping is a structural rearrangement of the same weighted sum — no new
weights, no behavioural change to the scalar.

**Pareto front:** at end-of-search, every strategy's `_build_result`
calls `pareto_front(history)` and stores the non-dominated subset on
`SearchResult.pareto_front`. Domination is the standard relation: `a`
dominates `b` iff `a` is no worse on every axis AND strictly better on
at least one. Candidates with `metrics.over_hard_cap=True` are excluded
from the front (their `canvas_fit` is `math.inf` by construction; they
would never appear on the front anyway, but the explicit exclusion keeps
the algorithm simple).

**Why 4 axes, not 7 raw metrics:** Pareto fronts in 7D collapse to "every
candidate is unique on at least one axis," yielding no diagnostic
signal. 4D with semantic groupings gives fronts of 3-5 candidates per
search of 16-50 iterations, exposing real trade-offs without combinatorial
explosion.

**Observability, not selection:** scalar score continues to drive every
search decision — Boltzmann acceptance in Smart, top-K in Staged,
plateau detection, winner selection. The Pareto front is read by the CLI
`explain` output and (in a future sub-project) by the calibration loop;
it does not change which candidate wins.

### Future work — evolutionary path to dominance-driven search

The current contracts (`ObjectiveVector`, `dominates`, `pareto_front`)
are sufficient to evolve toward a Pareto-driven search loop in a later
sub-project. Such a change would require:

1. **Smart's Boltzmann acceptance** would be replaced with a multi-objective
   scalarization (e.g. reference-point method or hypervolume contribution)
   or with a dominance-only criterion plus a tie-breaker.
2. **Plateau detection** would be redefined as "no new non-dominated
   candidate for N iterations" rather than scalar improvement.
3. **Winner selection from the final front** would use a scalarization
   rule (knee-point, min-hypervolume, or user-elicited preference)
   instead of `min(history, key=score)`.

This is **deferred**. The current sub-project provides only the
observability layer. The scalar continues to drive every search
decision.

## Calibration (closed-loop weight tuning)

`src/zabbix_automap/calibration/` is a first-class subsystem that tunes
the 7 user-facing `ScoreWeights` axes against a fixture set. Three
optimizers are available: `RandomSearchCalibrator` (uniform, no extra
dep), `GridSearchCalibrator` (full-factorial, deterministic), and
`BayesianSearchCalibrator` (Gaussian process via `scikit-optimize`).
The CLI `zabbix-automap calibrate` exposes them.

### Closed-loop architecture

```
zabbix-automap calibrate
        │
        ▼
CalibrationRunner.run(calibrator, space, budget)
        │
        ▼
calibrator.search(space, budget, objective_fn)
        │
        ▼
For each candidate ScoreWeights:
  per_fixture_evaluator(weights, fixture_name)
        │
        ▼
  cli_glue.evaluate_fixture(yaml, name, weights)
        │
        ▼
  TopologyGenerator + FakeMonitoringSource + Pipeline
        │
        ▼
  PipelineRunReport.search_history → FixtureRunSummary
        │
        ▼
CalibrationObjective.evaluate(per_fixture)
        │
        ▼
top_k candidates → CalibrationResult → JSON
```

### CalibrationObjective

The aggregator collapses the per-fixture `FixtureRunSummary` tuple into
a single calibration scalar. Default formula:

```
objective = sum across fixtures of (winner_score / max(baseline[fixture], 1.0))
```

Two additive penalties detect weight pathologies:

- **`pareto_collapse_penalty`** triggers when *every* fixture's
  `pareto_size <= 1` (no visible cross-axis trade-offs anywhere — the
  weights are biasing toward a single objective).
- **`axis_collapse_penalty`** triggers when *any* of the 4
  `ObjectiveVector` axes has zero variance across all fixtures' Pareto
  fronts (one axis is unconditionally pinned; the weights are ignoring
  its existence).

Both penalties are user-overridable via CLI flags
(`--pareto-collapse-penalty`, `--axis-collapse-penalty`).

### Optimizer choice

| Strategy | When to pick | Cost |
|---|---|---|
| `random` | Quick exploration; baseline competitor; no dep | O(budget) evaluations, uniform |
| `grid` | Deterministic, exhaustive on small spaces; reproducible reports | O(levels^7) evaluations |
| `bayesian` | Default; smartly explores; converges fast on continuous bounds | O(budget) evaluations, GP fit overhead |

### Playwright validation (opt-in)

`zabbix-automap calibrate --validate-top-n N` is the future hook for
running the top-N candidates through the live Zabbix renderer at port
8081, extracting post-layout DOM rects via `page.evaluate(_JS_GEOMETRY)`,
and comparing the pairwise text-rect overlap to the in-memory
`ScoringGeometry` value. The `drift_ratio = |dom - in_memory| / max(in_memory, 1)`
flags cases where the in-memory model materially diverges from the
rendered reality — calibration optimizing the wrong objective.

The validator currently runs as a standalone integration smoke test in
`tests/integration/calibration/test_validation_harness.py` (skips
cleanly when no SVG artefact is available). It cross-checks
`host_label × host_label` and `link_label × link_label` overlap only;
link-related metrics (`label × link_polyline`, `container_label × polyline`,
edge-overlap, container-border crossings) require extending
`_JS_GEOMETRY` to extract polylines, which is deferred future work.

### Baseline regeneration

`scripts/regen-calibration-baseline` re-runs the canonical fixture set
with default `ScoreWeights()` and rewrites
`tests/integration/calibration/baseline.json`. Run after any code change
that materially affects scoring or layout output.

### Removed legacy scripts

This sub-project replaced and deleted the following ad-hoc scripts:
`run_sweep.py`, `run_sweep_inmem.py`, `run_f4_experiment.py`,
`measure_score.py`, `test_measure_score.py`, and the
`test_cross_scorer_invariant.py` integration test (its concern is
covered by the new Playwright validation harness). Their roles are now
served by `zabbix-automap calibrate`. Historical experiments can be
reproduced by writing a custom `--space` YAML that pins all axes except
the dimension under study to a single bracketed range, and running
`--strategy random --budget N`.

## Adaptive heuristics (per-density, hybrid routing, cluster aspect)

Three independent improvements localise heuristic decisions where a
single global value previously applied to heterogeneous inputs.

### Per-density A* `cell_size`

`src/zabbix_automap/layout/density.py` exposes `compute_density(layout)`
(hosts per megapixel) and `density_aware_cell_size_ratio(density)`
(maps to 8 for sparse layouts, 16 for dense). The Staged search anchor
seeds `astar_cell_size_ratio` from the density-derived value before
evaluating the static `(8, 16)` pair; Smart's perturbation menu cycles
through both values starting from the density default. Density-seeded
initialisation of the search loop is documented as a deferred follow-up
(the static iteration `(8, 16)` already covers both candidate values
for current fixture sizes); the helper is wired and tested standalone.

### Hybrid routing per link characteristic

`HybridRoutingStrategy` (in `src/zabbix_automap/routing/hybrid.py`)
classifies each link via `routing/_classify.py::classify_link` and
dispatches to `gap_fill` (short_local: ≤ 200 px Manhattan AND same
parent container) or `astar` (long_cross_container: otherwise). Lane-
track is intentionally NOT in the dispatcher: lanes require a global
allocation pass; lane_track stays as a whole-layout strategy in the
search loop.

The dispatcher is enabled by a Protocol extension on `EdgeRouter`:

```python
class EdgeRouter(Protocol):
    def route(self, layout: LayoutResult) -> LayoutResult: ...
    def route_subset(
        self, layout: LayoutResult, links: Sequence[TopologyLink]
    ) -> LayoutResult: ...
```

Existing `route(layout)` is preserved as a thin delegate that calls
`route_subset(layout, layout.tree.links)`. All three pre-existing
routers (`AStarRoutingStrategy`, `LaneTrackStrategy`, `GapFillStrategy`)
implement `route_subset`. The internal A* sub-router inside
`HybridRoutingStrategy` always runs with `use_cache=False` to avoid
cache-key collisions documented on `AStarRoutingStrategy.route_subset`.

The hybrid strategy registers under the name `"hybrid"` in
`zabbix_automap.routing.ROUTERS`; `_ROUTING_NAMES` and
`_ROUTING_ESCALATION` in both Staged and Smart now include `"hybrid"`,
so the search loop can propose it as any other strategy.

### Cluster-aware aspect penalty

`ScoreWeights.cluster_aspect_penalty` (default 100.0) and
`Metrics.cluster_aspect_deviation_sum` introduce a per-container aspect
penalty. `ScoringGeometryBuilder` enumerates non-root containers with
≥2 children and exposes `aspect_qualifying_container_rects`; the
scorer sums per-container `max(0, |aspect - target| - tolerance)` and
folds the result into `canvas_fit`:

```
canvas_fit =
    weights.aspect_penalty × canvas_aspect_deviation
  + weights.canvas_growth × canvas_growth_over_budget
  + weights.cluster_aspect_penalty × cluster_aspect_deviation_sum
```

The `ObjectiveVector` 4-axis contract from sub-project 2 is preserved:
the new term is added to existing `canvas_fit`, NOT a new axis. Math
identity `objectives.total() == score` continues to hold (verified by
`test_score_equals_objectives_total_with_cluster_aspect`).

### Calibration

`WeightSearchSpace` extends to 8 axes with `cluster_aspect_penalty`
bounds `(10.0, 1000.0)`. All three optimizers (`Random`, `Grid`,
`Bayesian`) sample the new axis automatically; their per-axis tuples
gain one entry. Grid's full-factorial size becomes `levels^8` (default
3 levels = 6561 evaluations). `default_space.yaml` and `baseline.json`
are extended.

### Future deferreds

- Per-density tuning for non-A* routers (lane_track grid step,
  gap_fill spacing) — unjustified until calibration shows real drift.
- Lane_track in hybrid routing — requires lane allocator rewrite.
- 5th `ObjectiveVector` axis for cluster aspect — the rolled-into-
  canvas_fit approach preserves the sub-project 2 contract; promoting
  to a 5th axis would require revisiting `dominates`, `pareto_front`,
  the CLI explain block, and every consumer of the 4-axis shape.
- Multi-bucket hybrid classifier (host-cloud, mid-range trunks) —
  the v1 two-bucket split is deliberate; extend if calibration data
  shows clear per-class wins.
- Density-seeded initialisation of `astar_cell_size_ratio` in the
  search loop's first iteration — the helper is in place; the search
  integration is left for a follow-up.
