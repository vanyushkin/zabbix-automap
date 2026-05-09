# Typed Contracts Reference

Every typed dataclass and pydantic model that flows between pipeline
layers lives under `src/zabbix_automap/contracts/`. This is the canonical
reference: skim once when onboarding, return whenever you write a plugin.

> **Convention.** Internal pipeline contracts are frozen `@dataclass` (no
> mutation, hashable). Surface-level config and plugin params are
> pydantic models (validate at the boundary). `TopologyTree`, `NodeMetadata`,
> `TopologyLink`, `RenderPlan`, and `LayoutResult` are mutable dataclasses
> because layers populate them in place.

## File map

| File | What it defines |
|---|---|
| `contracts/facts.py` | `HostInterface`, `HostItem`, `RawHostFacts` |
| `contracts/enriched.py` | `ResolvedField[T]`, `EnrichedHost` |
| `contracts/topology.py` | `NodeType`, `LabelPlacement`, `NodeMetadata`, `HierarchyNode`, `ItemRef`, `TopologyLink`, `TopologyTree` |
| `contracts/layout.py` | `Geometry`, `LayoutResult` |
| `contracts/lanes.py` | `LaneGrid` (reserved row/col lanes for routing) |
| `contracts/scoring.py` | `CanvasTarget`, `GeometryScore`, scoring inputs/outputs |
| `contracts/search.py` | `SearchBudget`, `SearchResult` (layout-search outputs) |
| `contracts/render.py` | `ElementVisual`, `LinkVisual`, `MapDescriptor`, `RenderPlan`, `RenderedMap`, `RendererCapabilities`, `CleanupReport` |
| `contracts/primitives.py` | `ClientClaim`, `TopologyPrimitive`, `RouterPrimitive`, `HypervisorClusterPrimitive`, `ServerGroupPrimitive`, `TopologyPrimitiveUnion` |

All names below are re-exported from `zabbix_automap.contracts` so a
single import works:

```python
from zabbix_automap.contracts import (
    EnrichedHost,
    HierarchyNode,
    RawHostFacts,
    RenderPlan,
    TopologyTree,
)
```

## Facts: `MonitoringSource → Enrichment`

### `HostInterface`

**Producer**: `MonitoringSource` adapter.
**Consumer**: enrichment metadata sources (e.g. `SubnetRule`).

| Field | Type | Description |
|---|---|---|
| `name` | `str` | Interface name as the source reports it |
| `ip` | `str` | IP address |
| `is_main` | `bool` | True for the host's main interface |

### `HostItem`

**Producer**: `MonitoringSource.fetch_items()`.
**Consumer**: topology rules that need metric IDs for link labels.

| Field | Type | Description |
|---|---|---|
| `item_id` | `str` | Opaque, source-specific item identifier |
| `key` | `str` | Item key, e.g. `net.if.in[eth0]` |
| `units` | `str` | Display units, e.g. `bps` |

### `RawHostFacts`

Source-agnostic snapshot of a host. **No topology decisions** live in
this layer — it is intentionally a raw facts dump.

**Producer**: `MonitoringSource.fetch_hosts()`.
**Consumer**: `MetadataEnricher` (and downstream via `EnrichedHost.raw`).

| Field | Type | Description |
|---|---|---|
| `source` | `str` | Backend identifier, e.g. `"zabbix"` |
| `host_id` | `str` | Opaque, source-specific host id |
| `technical_name` | `str` | Hostname (machine-readable) |
| `display_name` | `str` | Visible name |
| `interfaces` | `list[HostInterface]` | All interfaces |
| `inventory` | `dict[str, str]` | Source-native inventory map |
| `tags` | `dict[str, list[str]]` | Tag namespace → list of values (multi-valued) |
| `macros` | `dict[str, str]` | User macros and their values |
| `groups` | `list[str]` | Host group names |
| `items` | `list[HostItem]` | Lazily populated; empty by default |

**Gotcha — items are lazy.** `MonitoringSource.fetch_hosts()` returns
`items=[]`. Topology rules that need them call
`MonitoringSource.fetch_items(host_ids, key_prefixes)` for a single
batched lookup; this keeps the bulk fetch cheap.

## Enriched: `Enrichment → TopologyEngine`

### `ResolvedField[T]`

A semantic field resolved from one or more sources, with provenance.
Generic — `T` is whatever the field's value type is (`str`,
`frozenset[str]`, `list[str]`, …).

**Producer**: `MetadataSource.resolve()` → `FieldResolver`.
**Consumer**: every layer downstream of enrichment that reads
`EnrichedHost`.

| Field | Type | Description |
|---|---|---|
| `value` | `T` | The resolved value |
| `source` | `str` | Provenance string, e.g. `"inventory.site_city"` |
| `confidence` | `float` | 0.0–1.0; set by the metadata source |
| `detail` | `str` | Optional diagnostic |

### `EnrichedHost`

**Producer**: `MetadataEnricher`.
**Consumer**: `ClientScope`, `TopologyRule.execute()` via
`TopologyContext.hosts`.

| Field | Type | Description |
|---|---|---|
| `raw` | `RawHostFacts` | Original facts retained for reference |
| `location` | `ResolvedField[str] \| None` | E.g. country / region |
| `city` | `ResolvedField[str] \| None` | E.g. city name |
| `role` | `ResolvedField[str] \| None` | `"router"`, `"hypervisor"`, `"vm"`, `"server"`, … |
| `segment` | `ResolvedField[str] \| None` | VLAN / DMZ / segment label |
| `clients` | `ResolvedField[frozenset[str]]` | Always present (may be empty set) |
| `networks` | `ResolvedField[list[str]]` | CIDRs claimed by the host |
| `peers` | `list[ResolvedField[str]]` | Peer hostnames (one per resolved macro / field) |
| `extras` | `dict[str, ResolvedField[object]]` | Plugin-extensible escape hatch |

**Gotcha — `extras`.** Plugins that need a field not in the canonical
schema put it in `extras`. Values are still `ResolvedField`, so
provenance is preserved.

## Topology: `TopologyEngine → LayoutAlgorithm`

### `NodeType` (enum)

`StrEnum` — values usable as plain strings.

| Value | Used for |
|---|---|
| `container` | Grouping nodes in the hierarchy (location / city / role) |
| `host` | A leaf monitoring host |
| `gateway` | A router / inter-site uplink host |
| `internet` | Synthetic Internet cloud node |
| `localnet` | Synthetic localnet (intra-city) node |
| `reference` | Cross-block ghost copy of a real node (replaces the legacy `metadata["is_ref"]` hack) |

### `LabelPlacement` (enum)

`StrEnum`. Where a link's metric label is displayed. **Topology decision,
not a rendering hint** — the renderer just executes what the builder
decided.

| Value | Used for |
|---|---|
| `node` | Label rendered in the source node (e.g. VM throughput in the VM card) |
| `link_line` | Label on the link-line midpoint (e.g. router → cloud) |
| `none` | No label |

### `NodeMetadata`

Typed replacement for the legacy `dict[str, object]` metadata.

**Producer / Consumer**: every `TopologyRule` reads and may augment it
via `applied_rules`.

| Field | Type | Description |
|---|---|---|
| `host` | `EnrichedHost \| None` | The host this node represents (None for synthetic nodes) |
| `source_node_id` | `str \| None` | For `REFERENCE` nodes — id of the canonical node |
| `applied_rules` | `list[str]` | Rules that touched this node, in order |

### `HierarchyNode`

A tree node. Tree is rooted at `TopologyTree.root`.

**Producer**: `InitialPlacementRule` creates the skeleton; later rules
mutate / add / move nodes via `TopologyContext`.
**Consumer**: `LayoutAlgorithm` populates `geometry`; `RenderPolicy`
reads visuals from it.

| Field | Type | Description |
|---|---|---|
| `id` | `str` | Stable node id (used as the renderer element id) |
| `label` | `str` | Display label (post-templating happens in `RenderPolicy`) |
| `node_type` | `NodeType` | See enum above |
| `children` | `list[HierarchyNode]` | Direct children (tree) |
| `metadata` | `NodeMetadata` | Provenance + host pointer |
| `geometry` | `Geometry \| None` | Populated by the layout layer |

### `ItemRef`

Reference to a metric item, resolved by a source for use in macros.

**Producer**: topology rules that look up link metrics.
**Consumer**: `RenderPolicy` uses `(technical_host, key)` to compose
`{?last(/host/key)}` macro labels.

| Field | Type | Description |
|---|---|---|
| `item_id` | `str` | Opaque source item id |
| `technical_host` | `str` | For `{?last(/host/key)}` macros |
| `key` | `str` | Item key |

### `TopologyLink`

An edge in the topology, with optional traffic metrics.

**Producer**: rules like `internet.peer_links` and
`router.outer_connectivity`.
**Consumer**: `RenderPolicy` (for `LinkVisual`s); renderer.

| Field | Type | Description |
|---|---|---|
| `source_id` | `str` | Source `HierarchyNode.id` |
| `target_id` | `str` | Target `HierarchyNode.id` |
| `lca_node_id` | `str` | Lowest-common-ancestor container; finalised by `finalize_links` |
| `in_metric` | `ItemRef \| None` | Inbound throughput item |
| `out_metric` | `ItemRef \| None` | Outbound throughput item |
| `label_placement` | `LabelPlacement` | See enum above |
| `applied_rules` | `list[str]` | Rules that produced / mutated this link |

### `TopologyTree`

The full topology: the root container plus all links. This is the
artefact the topology engine emits.

| Field | Type | Description |
|---|---|---|
| `root` | `HierarchyNode` | Tree root (synthetic top-level container) |
| `links` | `list[TopologyLink]` | All inter-host / inter-container edges |

## Layout: `LayoutAlgorithm → RenderPolicy`

### `Geometry`

Pixel rectangle. Frozen.

| Field | Type | Description |
|---|---|---|
| `x` | `int` | Top-left x |
| `y` | `int` | Top-left y |
| `width` | `int` | Width in pixels |
| `height` | `int` | Height in pixels |

### `LayoutResult`

Output of the layout layer. Carries the same `TopologyTree` (now with
`geometry` populated on every node) plus canvas dimensions and
icon sizing.

**Producer**: `LayoutAlgorithm.layout()`.
**Consumer**: `RenderPolicy.build_plan()`.

| Field | Type | Description |
|---|---|---|
| `tree` | `TopologyTree` | Tree with geometry filled in |
| `canvas` | `Geometry` | Total canvas dimensions |
| `icon_size` | `int` | Selected icon size (24–128 px) |
| `scale` | `float` | Scale factor; may exceed 1.0 for small topologies |

## Render: `RenderPolicy → MapRenderer`

### `ElementVisual`

Visual specification for one `HierarchyNode`. Frozen.

| Field | Type | Description |
|---|---|---|
| `icon_id` | `str` | Renderer-specific opaque icon id |
| `label_text` | `str` | Composed label (after templating) |
| `background_color` | `str \| None` | Optional fill color |
| `border_color` | `str \| None` | Optional border color |

### `LinkVisual`

Visual specification for one link. Frozen.

| Field | Type | Description |
|---|---|---|
| `label_text` | `str` | Final label text (after templating) |
| `style` | `str` | `"solid"` or `"dashed"` (renderer may extend) |

### `MapDescriptor`

Identity of one rendered map. Frozen.

| Field | Type | Description |
|---|---|---|
| `name` | `str` | Final map name (with prefix) |
| `dimensions` | `Geometry` | Canvas dimensions |
| `automap_marker` | `str` | Written to map description for cleanup safety |

**Gotcha — marker.** The marker (default `[automap-managed]`) MUST be
present in any map the renderer is willing to update or delete. Maps
without it are treated as user-managed.

### `RenderPlan`

The pure-data declarative instructions for ONE map.

**Producer**: `RenderPolicy.build_plan()`.
**Consumer**: `MapRenderer.render()`.

| Field | Type | Description |
|---|---|---|
| `descriptor` | `MapDescriptor` | Identity + cleanup marker |
| `layout` | `LayoutResult` | Geometry + canvas |
| `element_visuals` | `dict[str, ElementVisual]` | `node_id → visual` |
| `link_visuals` | `dict[tuple[str, str], LinkVisual]` | `(src_id, tgt_id) → visual` |

### `RenderedMap`

Result of a successful render. Frozen.

**Producer**: `MapRenderer.render()`.
**Consumer**: caller of `Pipeline.run()` (CLI prints; tests assert).

| Field | Type | Description |
|---|---|---|
| `target_id` | `str` | Renderer-specific id (e.g. Zabbix `sysmapid`) |
| `name` | `str` | Final map name |
| `url` | `str \| None` | Optional URL to view the rendered map |

### `RendererCapabilities`

What a renderer can do. Frozen. Returned by `MapRenderer.capabilities()`
so the layout / policy can adapt.

| Field | Type | Description |
|---|---|---|
| `supports_nested_maps` | `bool` | True if the renderer can drill-down into nested maps |
| `supports_link_labels` | `bool` | True if links can carry text labels |
| `supports_macros_in_labels` | `bool` | True if labels can embed live-evaluated macros (e.g. `{?last(/host/key)}`) |
| `max_elements_per_map` | `int \| None` | Optional cap; `None` = unlimited |
| `supports_dynamic_metrics` | `bool` | True if link labels can be live metric values |
| `supports_explicit_layout` | `bool` | True if x/y can be explicitly set |

### `CleanupReport`

Outcome of `MapRenderer.cleanup(marker)`. Frozen.

| Field | Type | Description |
|---|---|---|
| `removed_maps` | `list[str]` | Names of maps that were removed |
| `skipped_maps` | `list[str]` | Names of maps that did NOT carry the marker (preserved) |
| `errors` | `list[str]` | Human-readable error strings (one per failed delete) |

## Primitives: shared generator / builder vocabulary

`primitives.py` defines a small declarative vocabulary used by **both**
ends of the system:

- **Generator side** — `PrimitiveFactory` plugins consume a primitive
  and create matching hosts in monitoring, tagged for round-trip
  detection.
- **Builder side** — `TopologyRule` plugins detect those tag patterns
  in `EnrichedHost` lists and reconstruct the topology tree.

This shared vocabulary is what makes the round-trip property tests
possible.

These are **pydantic models** (not dataclasses) — they participate in
YAML config validation as part of `TopologySpec`.

### `ClientClaim`

A claim of a shared resource by a specific client. Used by primitives
that have multiple sub-units (e.g. VMs in a cluster) and want to
distribute them across claimants.

| Field | Type | Description |
|---|---|---|
| `client` | `str` | Client name |
| `unit_count` | `int \| None` | Optional; how many sub-units this client claims |
| `weight` | `float` | Relative weight for proportional allocation; default 1.0 |

### `TopologyPrimitive` (base)

Base class for all primitives. Carries a `type` discriminator and an
optional `claimed_by` list.

| Field | Type | Description |
|---|---|---|
| `type` | `str` | Discriminator (overridden in each subclass) |
| `claimed_by` | `list[ClientClaim] \| None` | Optional list of claimants |

### `RouterPrimitive`

```python
type: Literal["router"] = "router"
```

| Field | Type | Description |
|---|---|---|
| `index` | `int` | Index when a city has multiple routers (default 0) |
| `peer_cities` | `list[str]` | Cities this router peers with; sets `{$AUTOMAP_PEER}` / `{$AUTOMAP_PEER_2}` … macros |
| `os_type` | `Literal["linux", "snmp"]` | Selects template + monitoring style; default `"linux"` |
| `networks` | `list[str]` | CIDRs the router announces |

### `HypervisorClusterPrimitive`

```python
type: Literal["hypervisor_cluster"] = "hypervisor_cluster"
```

| Field | Type | Description |
|---|---|---|
| `mode` | `Literal["small", "large", "shared"]` | Cluster size archetype; default `"small"` |
| `vms_per_subnet` | `int` | Number of VMs per subnet; default 5 |
| `hypervisor_count` | `int` | Number of hypervisor hosts; default 1 |
| `subnet_count` | `int` | Number of subnets; default 1 |
| `internet_facing_vms` | `int` | How many VMs are internet-facing; default 1 |

### `ServerGroupPrimitive`

```python
type: Literal["server_group"] = "server_group"
```

| Field | Type | Description |
|---|---|---|
| `count` | `int` | Number of server hosts to create (required) |
| `role` | `str` | Role tag/label assigned to each server; default `"server"` |
| `addressing` | `Literal["public", "private"]` | Default `"public"` (TEST-NET-3 IPs + city `:edge` Internet link); `"private"` keeps the legacy private-rack scenario |
| `vpn_localnet` | `str \| None` | Optional segment id; when set, adds a dashed link to the matching localnet cloud (or the serving router fallback) |

### `TopologyPrimitiveUnion`

```python
TopologyPrimitiveUnion = Annotated[
    RouterPrimitive | HypervisorClusterPrimitive | ServerGroupPrimitive,
    Field(discriminator="type"),
]
```

A pydantic discriminated union over `type`. Use this annotation in any
config schema accepting "any block" (e.g. `CitySpec.blocks`).

## Plugin registries

Six registries select plugin implementations at config-load time. Five
are central dicts; the sixth (`LayoutAlgorithm`) does not yet have a
central registry — `AdaptiveLayoutAlgorithm` is the only built-in.

| Registry | File | Selects via | Built-ins |
|---|---|---|---|
| `SOURCES` | `sources/__init__.py` | `config.source.type` | `zabbix` |
| `RENDERERS` | `renderers/__init__.py` | `config.renderer.type` | `zabbix_sysmap` |
| `RULES` | `topology/rules/__init__.py` | each `config.topology.rules[].rule` | 12 built-ins (see `RULES` dict) |
| `FACTORIES` | `generator/factories/__init__.py` | each block's `type` in `topology_spec` | `router`, `hypervisor_cluster`, `server_group` |
| `METADATA_SOURCES` | `enrichment/sources/__init__.py` | (used by tests / extension; built-ins are wired via `pipeline.py::_METADATA_SOURCE_BUILDERS`) | empty by default |

The matching `Protocol` types are exported from the same `__init__.py`
so plugin authors get a clean import surface.

See `docs/plugins.md` for the full authoring walkthrough for each
plugin Protocol.

## NodeMetadata fields (post-2026-05-08)

| Field | Type | Set by | Read by |
|---|---|---|---|
| `host` | `EnrichedHost \| None` | `initial_placement` (always) | renderer (icon by role/host); render policy (label vars) |
| `source_node_id` | `str \| None` | `create_reference` | LCA / dedup logic |
| `applied_rules` | `list[str]` | every mutator (auto-recorded by `ctx.rule(...)`) | doctor/explain commands; J1 invariant |
| `kind` | `str \| None` | rules — see table below | rules disambiguating structurally-similar nodes |
| `extra` | `dict[str, str]` | rules — typed metadata bag | rules reading per-node properties |
| `geometry_hint` | `str \| None` | `initial_placement` (gateway -> "bottom") | `AdaptiveLayoutAlgorithm` |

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
