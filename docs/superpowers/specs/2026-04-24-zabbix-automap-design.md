# zabbix-automap — Design Specification

**Date:** 2026-04-24
**Status:** Approved

---

## Overview

`zabbix-automap` is a CLI tool that automatically generates and maintains Zabbix network maps
based on host inventory fields, host groups, and host macros. The primary goal is to keep maps
current and readable without manual effort.

The tool produces two outputs simultaneously:
- A **tree of linked drill-down maps** (one per hierarchy node, navigable by clicking containers)
- A **single global map** with full detail across all hierarchy levels

### Future scope
The modular architecture is intentionally designed to support additional monitoring systems
(beyond Zabbix) and additional renderers in the future — the Builder layer is decoupled from
both data source and output target.

---

## Architecture

```
YAML config
    ↓ (Pydantic validation)
Collector  →  raw hosts + inventory fields + groups + macros
    ↓
Builder    →  abstract hierarchy tree (HierarchyNode)
    ↓
Layout     →  tree with computed x,y,width,height for each node
    ↓
Renderer   →  Zabbix sysmaps (hierarchical tree + global map)
```

### Module structure

```
zabbix_automap/
├── config/
│   ├── schema.py           # Pydantic models
│   └── loader.py           # YAML loading + validation
├── collector/
│   └── zabbix.py           # Zabbix API client (hosts, inventory, groups, macros, items)
├── builder/
│   ├── graph.py            # Builds HierarchyTree from collected data
│   └── strategies/
│       ├── base.py         # Abstract base class for grouping strategies
│       ├── inventory.py    # Group by inventory field(s)
│       └── hostgroup.py    # Group by host groups
├── layout/
│   └── engine.py           # Recursive box-packing: computes x,y,width,height per node
├── renderer/
│   └── zabbix_sysmap.py    # HierarchyTree → Zabbix sysmaps (create/update)
├── generator/
│   ├── presets/
│   │   ├── datacenter.py   # Multi-level DC topology preset
│   │   ├── flat.py         # Flat network preset
│   │   └── mixed.py        # Mixed topology preset
│   ├── factory.py          # Creates hosts/groups/macros via Zabbix API
│   ├── metadata.py         # Realistic fake data (Faker)
│   └── cleanup.py          # Removes generated test data by tag
├── main.py                 # CLI entrypoint (typer): `map` and `generate` commands
├── config.example.yaml
├── pyproject.toml
└── tests/
    ├── unit/               # Builder, Layout, Config — no Zabbix dependency
    └── integration/        # Requires a real Zabbix instance
```

---

## Data Model

### Internal representation (Builder output)

The Builder produces a **HierarchyTree** — a tree of `HierarchyNode` objects. This is the
only data structure passed between Builder, Layout, and Renderer.

```python
@dataclass
class HierarchyNode:
    id: str                          # unique: "country:Russia", "dc:Moscow", "host:10001"
    label: str                       # display name
    node_type: Literal["container", "host", "gateway", "internet"]
    children: list[HierarchyNode]
    metadata: dict                   # raw Zabbix data (host id, inventory, etc.)
    # set by Layout engine:
    x: int = 0
    y: int = 0
    width: int = 0
    height: int = 0
```

Node types:
| Type | Description | Rendered as |
|---|---|---|
| `container` | Country / DC / Segment | Shape rectangle (Zabbix shape element) |
| `host` | Regular server/device | Host element |
| `gateway` | Router at container boundary | Host element, positioned at edge |
| `internet` | Abstract cloud node | Image element (cloud icon) |

### Inter-container links

Links are drawn at the level of the **lowest common ancestor** of both gateway nodes.
A link carries references to two items (in/out throughput) for live label display.

```python
@dataclass
class TopologyLink:
    source_id: str       # gateway host id
    target_id: str       # gateway host id or "internet"
    in_item_id: str      # Zabbix item id for inbound traffic
    out_item_id: str     # Zabbix item id for outbound traffic
```

---

## Configuration Schema

```yaml
zabbix:
  url: "https://zabbix.example.com"
  api_token: "your-token-here"     # takes priority if set
  user: "Admin"                    # used only if api_token is absent
  password: "zabbix"               # used only if api_token is absent
  # Validation: api_token OR (user + password) must be provided

map:
  root_name: "Network Overview"    # name of the top-level drill-down map
  name_prefix: "automap"           # sub-maps named: "automap: Russia", "automap: Russia / DC Moscow"
  width: 1920
  height: 1080
  update_existing: true            # update if map exists, create otherwise
  generate_global: true            # also generate one flat map with full detail
  global_map_name: "Network Global"

grouping:
  strategy: "inventory"            # inventory | hostgroup
  # inventory: group by inventory fields; levels[] defines the hierarchy depth
  # hostgroup: derive hierarchy from slash-separated group names (e.g. "DC/Moscow/VLAN100")
  levels:
    - inventory_field: "location"      # level 1: country / region
    - inventory_field: "site_city"     # level 2: datacenter / city
    - inventory_field: "tag"           # level 3: network segment / VLAN
  fallback_label: "Unknown"

connectivity:
  internet_node: true
  gateway_group: "Routers"              # host group that marks gateway hosts
  peer_macro: "{$AUTOMAP_PEER}"         # host macro: peer hostname (priority 1)
  peer_inventory_field: "alias"         # inventory field: peer hostname (priority 2)
  # fallback: connect to Internet node
  link_in_item: "net.if.in[{$LINK_IF}]"    # item key for inbound throughput
  link_out_item: "net.if.out[{$LINK_IF}]"  # item key for outbound throughput

layout:
  padding: 40            # pixels between container border and its children
  host_size: 48          # width/height of a host element icon
  min_container_width: 200
  min_container_height: 150

generator:
  tag_prefix: "automap-generated"   # tag added to all generated objects for cleanup
  preset: "datacenter"              # datacenter | flat | mixed
  host_count: 50
```

---

## Components

### Collector (`collector/zabbix.py`)

Connects to Zabbix API using token-first auth. Fetches:
- All enabled hosts with full inventory
- Host groups per host
- Host macros (for peer resolution)
- Interface items matching `link_in_item` / `link_out_item` patterns on gateway hosts

Returns a flat list of `RawHost` dataclass objects. No topology logic here.

### Builder (`builder/`)

Accepts `list[RawHost]` and `GroupingConfig`, returns `HierarchyTree`.

**Strategy pattern:** `GroupingStrategy` base class with two implementations:
- `InventoryStrategy`: reads `grouping.levels`, builds path per host from inventory fields
  with `fallback_label` for missing values
- `HostGroupStrategy`: derives hierarchy from Zabbix host group name — assumes slash-separated convention: `DC/Moscow/VLAN100`

Gateway hosts (members of `gateway_group`) are placed at the deepest container level they
belong to but flagged as `node_type="gateway"`.

Inter-container links are resolved:
1. Check `{$AUTOMAP_PEER}` macro on gateway host
2. Fallback to `peer_inventory_field`
3. Fallback to Internet node

### Layout Engine (`layout/engine.py`)

Recursive bottom-up box packing:
1. Leaf nodes (hosts, gateways) get fixed size `host_size × host_size`
2. Container size = grid-packed children + `padding` on all sides
3. Children are arranged in rows (simple left-to-right, top-to-bottom grid)
4. Gateway nodes are placed along the bottom edge of their container, distributed evenly if multiple gateways exist

Outputs absolute pixel coordinates within a canvas of `map.width × map.height`.
For the global map, a single layout pass covers the full tree.
For hierarchical maps, layout is computed independently per level.

### Renderer (`renderer/zabbix_sysmap.py`)

Traverses `HierarchyTree` and calls Zabbix API:

**Hierarchical mode:**
- Creates one sysmap per `HierarchyNode` of type `container`
- Container's children that are themselves containers → rendered as `map` type elements
  (drill-down link to the child sysmap)
- Container's children that are hosts/gateways → rendered as `host` type elements
- `internet` node → rendered as `image` element with cloud icon
- Links rendered with item references for live throughput labels

**Global mode:**
- Single sysmap pass with all nodes rendered at their computed positions
- Container nodes rendered as Shape rectangles (no drill-down)
- All hosts rendered inside their containers

Idempotency: on re-run, existing sysmaps with matching names are updated (not duplicated).
All generated maps are tagged with `name_prefix` for safe bulk deletion.

### Generator (`generator/`)

Three presets producing realistic test topologies:

| Preset | Structure |
|---|---|
| `datacenter` | 2–3 countries, 2 DCs each, 3 VLANs per DC, N hosts + 1 router per VLAN |
| `flat` | 1 segment, N hosts, no routers |
| `mixed` | 1 country with DC + 1 country flat network, connected via routers |

`metadata.py` uses `Faker` to generate: hostnames, IPs (private ranges), locations, cities,
device types. All generated objects are tagged with `generator.tag_prefix` for cleanup.

`cleanup.py` removes all Zabbix objects (hosts, groups, maps) carrying the tag prefix.

---

## CLI Interface

```
# Build maps
zabbix-automap map --config config.yaml

# Generate test data
zabbix-automap generate --config config.yaml --preset datacenter --count 50

# Clean up generated test data
zabbix-automap generate --config config.yaml --cleanup
```

Built with `typer`. Config path defaults to `./config.yaml`.

---

## Testing Strategy

### Unit tests (no Zabbix required)
- `config/`: invalid YAML, missing auth, partial config
- `builder/`: strategy logic, fallback label, gateway detection, peer resolution
- `layout/`: box packing correctness, padding, min sizes, gateway edge placement
- `renderer/`: sysmap payload structure (mock API calls)

### Integration tests (require local Zabbix)
- Full pipeline: generate → map → verify sysmaps created
- Idempotency: run `map` twice, verify no duplicates
- Cleanup: generate → cleanup → verify objects removed
- Auth: token auth and user/password auth

---

## Dependencies

| Package | Purpose |
|---|---|
| `pyzabbix` | Zabbix API client |
| `pydantic` | Config validation |
| `pyyaml` | YAML parsing |
| `typer` | CLI |
| `faker` | Test data generation |
| `pytest` | Test runner |
| `ruff` | Linter + formatter |
| `mypy` | Type checking |

Python minimum version: **3.11**

---

## Out of Scope (current version)

- LLDP/CDP-based link discovery
- Real-time daemon mode
- Web UI
- Non-Zabbix renderers
- Authentication beyond token / user+password
