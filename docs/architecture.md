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

Six plugin Protocols, each in its own registry. New plugins are typically a
single file plus a one-line registration in the registry.

| Protocol | Where defined | Registry | What you build |
|---|---|---|---|
| `MonitoringSource` | `sources/base.py` | `sources/__init__.py::SOURCES` | Adapter to a monitoring system (Zabbix, future Prometheus, …). Bulk-fetch `RawHostFacts`, batched item lookup, macro resolution. |
| `MetadataSource` | `enrichment/sources/base.py` | `enrichment/sources/__init__.py::METADATA_SOURCES` | Resolver for one semantic field from one mechanism (inventory field, tag, macro, host group, subnet rule, hostname pattern, YAML override, default). |
| `TopologyRule` | `topology/rules/base.py` | `topology/rules/__init__.py::RULES` | Mutates the `TopologyTree` via the high-level `TopologyContext` DSL. Each rule has a unique name, a priority, and a pydantic Params model. |
| `LayoutAlgorithm` | `layout/base.py` | (constructed by `Pipeline`; no central registry yet — `AdaptiveLayoutAlgorithm` is the only built-in) | Computes geometry for a `TopologyTree` against a renderer's capabilities. |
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
│   ├── topology.py              #   HierarchyNode, TopologyLink, TopologyTree
│   ├── layout.py                #   LayoutResult, Geometry
│   ├── render.py                #   RenderPlan, RenderedMap, *Visual
│   └── primitives.py            #   RouterPrimitive, HypervisorClusterPrimitive, …
├── config/                      # pydantic schemas for AppConfig + sub-configs
├── sources/                     # MonitoringSource Protocol + Zabbix adapter
│   ├── base.py
│   ├── zabbix.py                #   ZabbixMonitoringSource
│   └── _testing.py              #   FakeMonitoringSource (no Docker)
├── enrichment/
│   ├── pipeline.py              #   EnrichmentPipeline
│   ├── resolver.py              #   FieldResolver (chained MetadataSources)
│   ├── peers.py                 #   PeerResolver (peer-macro chasing)
│   └── sources/                 #   MetadataSource implementations
├── topology/
│   ├── engine.py                #   TopologyEngine (priority-ordered rules)
│   ├── context.py               #   TopologyContext (the rule DSL)
│   ├── lca.py                   #   finalize_links / prune_empty_containers
│   ├── declarative.py           #   declarative-mode tree from TopologySpec
│   └── rules/                   #   TopologyRule implementations (8 built-in)
├── layout/
│   ├── base.py                  #   LayoutAlgorithm Protocol
│   └── adaptive.py              #   AdaptiveLayoutAlgorithm
├── render_policy/
│   ├── policy.py                #   RenderPolicy (build_plan)
│   ├── matchers.py              #   ElementMatcher, LinkMatcher
│   ├── templating.py            #   safe label templating
│   └── defaults.py              #   built-in policy
├── renderers/
│   ├── base.py                  #   MapRenderer Protocol
│   └── zabbix_sysmap.py         #   ZabbixSysmapRenderer
├── generator/
│   ├── orchestrator.py          #   TopologyGenerator (drives factories)
│   ├── host_writer.py           #   MonitoringHostWriter Protocol
│   ├── zabbix_host_writer.py    #   ZabbixHostWriter
│   ├── factories/               #   PrimitiveFactory implementations
│   ├── metrics/                 #   Synthetic metrics pusher
│   └── templates/               #   Bundled YAML templates + import logic
└── cleanup/
    └── automap_cleanup.py       #   Safe map + host cleanup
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

## Definition of done — topology follow-ups (2026-05-08)

`feat/topology-followups` shipped when:

- [x] Every review finding from the post-refactor audit (T1–T11, L1–L7,
      R1–R3, Z1–Z5, E1–E3, P1–P3, Q1–Q2) is closed or explicitly deferred
      (Z5 is documentation-only — workaround documented above; future spec
      may introduce `NodeType.UPLINK_PROBE`).
- [x] `scripts/qa.sh` exits 0, including the visual smoke case.
- [x] `pytest --cov-fail-under=90` holds (final coverage 93.30%).
- [x] No suppressions added to source code (`# type: ignore`, `# noqa`,
      `# pylint: disable`, `# nosec`, `# pragma: no cover` are all
      forbidden).
- [x] `docs/plugins.md`, `docs/architecture.md`, `docs/contracts.md`
      reflect:
    - declarative rules section in `plugins.md` (Phase D),
    - LOCALNET/INTERNET healthstate workaround in `architecture.md` (Phase G5),
    - `NodeMetadata.kind` / `NodeMetadata.extra` / `geometry_hint`
      conventions in `contracts.md`,
    - `LinkVisual.metric_template` placeholder syntax in `contracts.md`.
- [ ] Branch merged to `main` via `--no-ff`, single merge commit, worktree
      removed. *(checked at merge time)*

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

## Metric stamping (pre-fetch pattern)

`metric_stamping` is a pure-data topology rule: it does not call
`MonitoringSource`. Instead, `Pipeline.run` prefetches WAN items for every
router after enrichment and stores them in `EnrichedHost.extras['wan_items']`
as `ResolvedField[object]` (whose `.value` is a `tuple[ItemRef, ItemRef]`).
The rule then reads those ItemRefs and stamps them on the matching
`host:<id> -> internet:<city>:wan` link. This keeps rules I/O-free
(testable with no FakeMonitoringSource) and restricts network calls to the
pipeline orchestration layer.

Item key resolution (`sources/wan_items.py`) consults the host macro
`{$AUTOMAP_WAN_IF}` first; falls back to per-template defaults
(Linux → `net.if.in[eth0]/out[eth0]`, MikroTik SNMP →
`ifHCInOctets[ether1]/ifHCOutOctets[ether1]`).
