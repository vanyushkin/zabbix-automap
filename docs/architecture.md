# Architecture

## Overview

`zabbix-automap` follows a strict linear pipeline. Each stage receives a typed data structure from the previous stage and hands a typed data structure to the next. No stage reaches across layer boundaries.

```
YAML config
    │
    ▼
┌─────────────┐
│   config/   │  Load & validate YAML → AppConfig (Pydantic models)
└──────┬──────┘
       │ AppConfig
       ▼
┌─────────────┐
│ collector/  │  Zabbix API → list[RawHost]
└──────┬──────┘
       │ list[RawHost]
       ▼
┌─────────────┐
│  builder/   │  Topology logic → HierarchyTree
└──────┬──────┘
       │ HierarchyTree
       ▼
┌─────────────┐
│  layout/    │  Box-packing → HierarchyTree (x/y/w/h populated)
└──────┬──────┘
       │ HierarchyTree (with coordinates)
       ▼
┌─────────────┐
│ renderer/   │  Zabbix sysmap API calls
└─────────────┘
```

Only `collector/` and `renderer/` talk to Zabbix. `builder/` and `layout/` are monitoring-system-agnostic.

---

## Core data structures

Defined in [src/zabbix_automap/models.py](../src/zabbix_automap/models.py).

### `RawHost`

Flat representation of one Zabbix host as fetched by the collector. Carries everything needed by the builder — no Zabbix-specific types.

```python
@dataclass
class RawHost:
    host_id: str
    hostname: str
    display_name: str
    inventory: dict[str, str]       # all inventory fields
    groups: list[str]               # group names
    macros: dict[str, str]          # e.g. {"{$AUTOMAP_PEER}": "router-fra"}
    is_gateway: bool                # True if host is in gateway_group
    link_in_item_id: str            # Zabbix item id, or "" if not found
    link_out_item_id: str           # Zabbix item id, or "" if not found
```

### `HierarchyNode`

A node in the tree. `node_type` determines how the node is rendered:

| Type | Rendered as |
|------|-------------|
| `container` | Nested rectangle (shape); drill-down link if it has sub-maps |
| `host` | Zabbix host element (`selementtype=0`) |
| `gateway` | Zabbix host element, placed at bottom edge of its container |
| `internet` | Image element (`selementtype=3`) |

```python
@dataclass
class HierarchyNode:
    id: str                         # unique path-based id, e.g. "root/Russia/Moscow"
    label: str
    node_type: NodeType             # "container" | "host" | "gateway" | "internet"
    children: list[HierarchyNode]
    metadata: dict[str, object]     # carries RawHost for host/gateway nodes
    x: int; y: int                  # populated by layout engine
    width: int; height: int
```

### `TopologyLink`

An inter-gateway link. The renderer draws this as a Zabbix map link on the map of the Lowest Common Ancestor (LCA) container.

```python
@dataclass
class TopologyLink:
    source_id: str                  # HierarchyNode.id of source gateway
    target_id: str                  # HierarchyNode.id of target (or "internet")
    in_item_id: str                 # Zabbix item id for inbound bps
    out_item_id: str                # Zabbix item id for outbound bps
    lca_node_id: str                # id of the lowest common ancestor container
```

### `HierarchyTree`

The sole data structure crossing layer boundaries between builder, layout, and renderer.

```python
@dataclass
class HierarchyTree:
    root: HierarchyNode
    links: list[TopologyLink]
```

---

## Layers in detail

### `config/`

**Files:** `schema.py`, `loader.py`

Pydantic v2 models validate the YAML at load time. Auth cross-validation is done with `@model_validator(mode="after")` — at least one of (`api_token`) or (`user` + `password`) must be present. All config classes use sensible defaults so a minimal config only needs `zabbix` and `grouping`.

### `collector/`

**File:** `zabbix.py`

`collect_hosts(cfg, conn)` returns `list[RawHost]`. It:

1. Authenticates (token-first).
2. Fetches all hosts with their inventory, groups, and macros in a single API call each.
3. Marks hosts as gateways if they belong to `connectivity.gateway_group`.
4. Resolves `link_in_item_id` / `link_out_item_id` via `item.get` filtered by the configured key patterns.
5. Always calls `zapi.logout()` in a `finally` block.

The collector is the only place that knows Zabbix host IDs or item IDs.

### `builder/`

**Files:** `graph.py`, `strategies/base.py`, `strategies/inventory.py`, `strategies/hostgroup.py`

`build_tree(hosts, grouping, connectivity)` constructs the `HierarchyTree`.

**Grouping strategies** implement `GroupingStrategy.get_path(host) -> list[str]`. The path is a list of container labels from root to parent — e.g. `["Russia", "Moscow", "VLAN-100"]`. The builder calls `get_path` for each host and navigates/creates the container chain.

**Two-pass link resolution:**

- *Pass 1* — iterate over all gateways, resolve peer hostnames (via macro then inventory field), create `TopologyLink` objects. Track which gateways are connected.
- *Pass 2* — for each gateway not in the connected set, add an Internet link (if `internet_node: true`).

This two-pass approach correctly handles asymmetric peer configurations: if router-A has `{$AUTOMAP_PEER}=router-B` but router-B has no macro pointing back, router-B is considered "connected" (it is the target of A's link) and does not get a spurious Internet link.

**LCA computation** for cross-container links: walk ancestor paths for both nodes, find the deepest common node. The link is rendered on that container's map.

### `layout/`

**File:** `engine.py`

`compute_layout(tree, cfg)` mutates node coordinates in-place.

**Two recursive passes:**

1. `_compute_size(node)` — bottom-up. Leaf nodes get `host_size × host_size`. Containers compute their size from a grid of children: regular children fill a `max_columns`-wide grid; gateway children are placed separately at the bottom edge.

2. `_place_children(node)` — top-down. Assigns absolute `x, y` to each child. Regular children flow left-to-right, wrapping at `max_columns`. Gateways are centered at the bottom edge of the container.

Containers respect `min_container_width` and `min_container_height` even when they have few or no children.

### `renderer/`

**File:** `zabbix_sysmap.py`

`ZabbixSysmapRenderer` converts the tree to Zabbix API calls.

- `render_global(tree)` — one flat map containing all hosts and gateways as elements, containers as shapes (decorative rectangles), and all topology links.
- `render_hierarchical(tree)` — post-order traversal. Each container node becomes a sysmap. Child containers are represented as `selementtype=1` (map/drill-down) elements. Hosts and gateways become `selementtype=0`. The Internet node becomes `selementtype=3` (image).
- `_upsert_sysmap(name, payload)` — calls `map.get(filter={name})` first; updates if found, creates if not. Returns the `sysmapid` as a string.
- Link labels use Zabbix expression macros: `↑{?last(,<in_item_id>,)} ↓{?last(,<out_item_id>,)}` so labels show live throughput.

### `generator/`

**Files:** `factory.py`, `metadata.py`, `cleanup.py`, `presets/`, `topology/`, `metrics/`, `templates/`

Test data generation is entirely independent from the map pipeline. It writes directly to Zabbix via the same `ZabbixAPI` client.

- `HostMetadataGenerator` produces deterministic fake data (Faker with `seed + index` per host) — OS type, location, VLAN, etc.
- `ZabbixFactory` wraps low-level `host.create` / `hostgroup.get` / `host.massadd` calls. Carries a `template_ids` dict mapping OS type to Zabbix template ID.
- `cleanup_generated` deletes hosts by tag and maps by name prefix.

**`presets/topology.py`** — `TopologyBuilder` is the sole orchestrator. It reads `list[CityConfig]`
from config, iterates cities and their block configs, constructs the appropriate `TopologyBlock`
instances, and calls `block.generate(ctx)` for each. New topologies are expressed entirely in
`config.yaml`; no Python changes are needed for new city/block combinations.

**`topology/`** — composable building blocks consumed by `TopologyBuilder`. `GenerateContext` is the shared bag of state (factory, location, IP pool, metadata generator, template IDs) passed to each block. `TopologyBlock` protocol defines the `generate(ctx) -> list[str]` interface. Blocks: `RouterNode`, `HypervisorCluster` (three modes: small/large/shared), `ServerGroup`, `IpPool`.

**`metrics/`** — synthetic metrics subsystem for the `zabbix-automap metrics` CLI command.
- `ScenarioEngine` maps a seed (0–100) to per-host chaos scenarios (disk, network, service faults).
- `MetricsPusher` creates Zabbix trapper items per host (disk/inode/I/O, network interfaces, services, hostname) and pushes values via `history.push`. Supports one-shot snapshots and continuous loop mode.
- `schema.py` holds OS-keyed constants (partitions, interfaces, services, value ranges).

**`templates/`** — `TemplateManager` imports the bundled synthetic YAML templates ("Linux by Zabbix agent [synthetic]", "Windows by Zabbix agent [synthetic]") into Zabbix if not already present, and returns their template IDs. `export_templates.py` is a developer utility that regenerates the YAML files from a live Zabbix instance.

---

## Key design decisions

**Containers not lines** — maps use nested Shape rectangles for grouping, not force-directed graphs. Host-to-host lines are reserved for gateway-to-gateway topology links only.

**Zabbix isolation** — `builder/` and `layout/` never import from `zabbix_utils`. This makes them independently testable and potentially reusable with other monitoring backends.

**Idempotent runs** — `_upsert_sysmap` uses name-based lookup. Re-running the tool updates existing maps rather than creating duplicates.

**Token-first auth** — `api_token` is checked before `user/password`. Zabbix API tokens do not expire on session logout, so the `finally: zapi.logout()` is safe.

**Two-pass builder** — single-pass peer resolution would create spurious Internet links for gateways that are targets of other gateways' peer macros but have no outgoing peer configuration themselves.
