# User Guide

## Installation

### Prerequisites

- Python 3.11 or newer
- Access to a Zabbix 7.x instance (API)
- An API token **or** user/password credentials

### Install

```bash
git clone <repo>
cd zabbix-automap

python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e .
```

The `zabbix-automap` command becomes available in the activated environment. You can also run it as a module: `python -m zabbix_automap`.

---

## Configuration file

Copy `config.example.yaml` to `config.yaml` and edit it. Pass a different path with `--config`.

### `zabbix` — connection

```yaml
zabbix:
  url: "https://zabbix.example.com"
  api_token: "your-token-here"   # preferred; omit for user/password
  # user: "Admin"
  # password: "zabbix"
```

`api_token` takes priority when both are set. At least one auth method must be provided.

### `map` — output map settings

```yaml
map:
  root_name: "Network Overview"   # title of the root/global map
  name_prefix: "automap"          # prefix for all created sysmaps
  width: 1920                     # canvas width in pixels
  height: 1080                    # canvas height in pixels
  update_existing: true           # update maps that already exist
  generate_global: true           # also produce a flat global map
  global_map_name: "Network Global"
```

### `grouping` — how hosts are placed in the hierarchy

**Strategy `inventory`** — reads named inventory fields to build the hierarchy path.

```yaml
grouping:
  strategy: "inventory"
  levels:
    - inventory_field: "location"    # top level  (e.g. "Russia", "Germany")
    - inventory_field: "site_city"   # mid level  (e.g. "Moscow", "Frankfurt")
    - inventory_field: "tag"         # leaf level (e.g. "VLAN-100", "DMZ")
  fallback_label: "Unknown"          # used when an inventory field is empty
```

**Strategy `hostgroup`** — uses the host's group name. The first group containing `/` is split on `/` to build the path (`Russia/Moscow/VLAN-100` → three levels).

```yaml
grouping:
  strategy: "hostgroup"
  fallback_label: "Unknown"
```

### `connectivity` — topology links between gateways

```yaml
connectivity:
  internet_node: true              # add an Internet node for isolated gateways
  gateway_group: "Routers"         # hosts in this group are treated as gateways
  peer_macro: "{$AUTOMAP_PEER}"    # macro holding the peer hostname
  peer_inventory_field: "notes"    # fallback: inventory field holding peer hostname
  link_in_item: "net.if.in[{$LINK_IF}]"
  link_out_item: "net.if.out[{$LINK_IF}]"
```

Peer resolution order for each gateway:

1. `{$AUTOMAP_PEER}` host macro
2. `peer_inventory_field` inventory value
3. Internet node (if `internet_node: true` and no peer found)

### `layout` — canvas geometry

```yaml
layout:
  padding: 40            # pixels between elements inside a container
  host_size: 48          # width and height of a host icon
  min_container_width: 200
  min_container_height: 150
  max_columns: 6         # max icons per row inside a container
```

### `generator` — test data

```yaml
generator:
  tag_prefix: "automap-generated"   # tag applied to generated hosts
  seed: null                        # integer for reproducible output
  metrics_seed: null                # chaos level 0–100 for metrics command (null → uses seed)
  metrics_interval: 60              # seconds between pushes in loop mode
  topology:                         # list of cities; each city has a list of blocks
    - location: Russia
      city: Moscow
      blocks:
        - type: router
          peer_cities: [SPb]
        - type: hypervisor_cluster
          mode: large
          vms_per_subnet: 5
    - location: Russia
      city: SPb
      blocks:
        - type: router
          peer_cities: [Frankfurt]
        - type: server_group
          count: 5
    - location: Germany
      city: Frankfurt
      blocks:
        - type: router
          peer_cities: [Moscow]
        - type: hypervisor_cluster
          mode: small
```

### Top-level options

```yaml
dry_run: false     # when true, no writes reach Zabbix
log_level: "INFO"  # DEBUG | INFO | WARNING | ERROR
```

---

## Building maps

```bash
# Default config path (config.yaml)
python -m zabbix_automap map

# Explicit path
python -m zabbix_automap map --config /etc/zabbix-automap/prod.yaml

# Preview without writing anything
python -m zabbix_automap map --dry-run
```

What happens:

1. All hosts are fetched from Zabbix (filtered to those in `gateway_group` and those with relevant inventory).
2. Each host is placed in the hierarchy according to the configured grouping strategy.
3. Gateway-to-gateway topology links are resolved (two-pass: peer connections first, Internet fallback second).
4. A recursive box-packing layout assigns pixel coordinates to every node.
5. Zabbix sysmaps are upserted (created or updated) — one per container node, plus an optional global map.

### Map naming

Maps are named `<name_prefix>/<path>`, e.g.:
- `automap/Russia`
- `automap/Russia/Moscow`
- `automap/Russia/Moscow/VLAN-100`
- `Network Global` (the root overview)

Drill-down links connect parent maps to child maps automatically.

---

## Generating test data

The generator creates realistic hosts in Zabbix so you can test maps without touching a
production instance. The topology is defined entirely in `config.yaml` under `generator.topology`.

```bash
# Generate hosts from config.yaml topology
python -m zabbix_automap generate

# Reproducible run
python -m zabbix_automap generate --seed 42

# Remove all generated hosts and maps
python -m zabbix_automap generate --cleanup --yes
```

### Topology blocks

Each city in `generator.topology` contains a list of `blocks`. Each block is one of:

| Block type | Key fields | What it creates |
|------------|-----------|-----------------|
| `router` | `index` (default 0), `peer_cities`, `os_type` (`linux`/`snmp`, default `linux`) | One router host in the "Routers" group; sets `{$AUTOMAP_PEER}` / `{$AUTOMAP_PEER_2}` … macros |
| `hypervisor_cluster` | `mode` (`small`/`large`/`shared`), `vms_per_subnet`, `subnet_count` | One hypervisor host + N VMs per subnet |
| `server_group` | `count` | N generic server hosts |

**Multi-uplink routers** — list multiple cities in `peer_cities` to set several peer macros on one
router host:

```yaml
- type: router
  peer_cities: [Frankfurt, VPN-Hub]  # → {$AUTOMAP_PEER} + {$AUTOMAP_PEER_2}
```

**Transit routers** — a city with a router but no `peer_cities` acts as a pure target (hub):

```yaml
- location: Transit
  city: VPN-Hub
  blocks:
    - type: router   # no peer_cities — targeted by others, no outgoing link
```

Generated hosts carry a tag `<tag_prefix>:true` so cleanup can target them precisely.

---

## Pushing synthetic metrics

The `metrics` command pushes synthetic metric values to the generated hosts, making the maps live and visually interesting. It creates Zabbix trapper items per host (disk, network, services) and drives them through configurable chaos scenarios.

```bash
# Push a single snapshot (one-shot)
zabbix-automap metrics --config config.yaml --snapshot

# Push continuously every 60 s (Ctrl+C to stop)
zabbix-automap metrics --config config.yaml --loop

# Use a specific chaos level (0 = all healthy, 100 = maximum chaos, 50 = ~half hosts affected)
zabbix-automap metrics --config config.yaml --snapshot --seed 50
```

`--seed` overrides `generator.metrics_seed` from the config file, which in turn falls back to `generator.seed`. Values outside 0–100 are rejected.

### Chaos scenarios

Each host is assigned a scenario driven by the seed:

| Scenario | What triggers |
|----------|---------------|
| `healthy` | All values in normal range |
| `disk_warning` | One partition at 75–85 % usage |
| `disk_critical` | One partition at 92–98 % usage |
| `net_saturated` | One interface at 90–99 % capacity |
| `service_down` | One service (sshd / nginx / TermService …) reports 0 |

Values use a random-walk model, so consecutive pushes in loop mode produce smooth trends rather than noise.

---

## Integration with Zabbix Docker (for testing)

```bash
# Start Zabbix 7.2 stack
docker compose -f docker-compose.test.yml up -d

# Wait ~60 seconds, then open http://localhost:8080
# Login: Admin / zabbix
# Create an API token: Administration → API tokens

export ZABBIX_URL=http://localhost:8080
export ZABBIX_TOKEN=<token>

# Generate test hosts
python -m zabbix_automap generate --config config.yaml

# Build maps
python -m zabbix_automap map --config config.yaml

# Tear down
docker compose -f docker-compose.test.yml down -v
```

---

## Troubleshooting

**`Config file not found`** — pass the correct path with `--config`.

**`Provide api_token or both user and password`** — check the `zabbix` section in your config; at least one auth method must be set.

**Maps not appearing** — enable `DEBUG` logging (`log_level: DEBUG`) and check the output. Make sure `update_existing: true` if maps already exist.

**Hosts missing from maps** — verify that the inventory fields you configured under `grouping.levels` are populated on those hosts in Zabbix.

**Gateway not linked** — the gateway must be in the group named in `connectivity.gateway_group`, and either the `{$AUTOMAP_PEER}` macro or the `peer_inventory_field` must contain the **hostname** (not display name) of its peer.
