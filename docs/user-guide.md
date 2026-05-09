# User Guide

## What is zabbix-automap

`zabbix-automap` is a CLI tool that auto-generates and maintains Zabbix
network maps from host metadata. It reads inventory fields, host groups,
tags, and macros to discover the topology, then renders one map per
hierarchy container plus optional per-tenant and admin-overview maps.
Re-running updates existing maps in place — never duplicates them.

## Install

### Prerequisites

- Python 3.11 or newer
- Access to a Zabbix 7.x instance (API)
- An API token, or user / password credentials

### From source

```bash
git clone <repo>
cd zabbix-automap

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
.venv/bin/pip install -e .
```

The `zabbix-automap` console script becomes available, and you can also
run the package directly: `python -m zabbix_automap`.

## Quickstart

```bash
# 1. Copy the example config
cp config.example.yaml config.yaml

# 2. Edit zabbix connection
#    - source.url
#    - source.api_token   (preferred; fall back to user/password)
$EDITOR config.yaml

# 3. (Optional) generate test infrastructure into Zabbix
.venv/bin/python -m zabbix_automap generate --config config.yaml

# 4. (Optional) push synthetic metrics so links show traffic
.venv/bin/python -m zabbix_automap metrics --config config.yaml --snapshot

# 5. Build the maps
.venv/bin/python -m zabbix_automap map --config config.yaml
```

Open Zabbix → Monitoring → Maps. You'll find one map per container in the
hierarchy plus an admin overview.

## CLI commands

### `map` — build network maps

```
python -m zabbix_automap map [OPTIONS]
```

| Option | Default | Description |
|--------|---------|-------------|
| `--config`, `-c` | `config.yaml` | Path to the YAML config |
| `--dry-run` | false | Reserved (legacy parity); the new pipeline always writes |

Behavior:

1. `ZabbixMonitoringSource` fetches all hosts in one batched API call.
2. `MetadataEnricher` resolves `location` / `city` / `role` / `clients` /
   `networks` / `peers` per host, with provenance.
3. `ClientScope` filters per tenant (or no-op for admin / unscoped).
4. `TopologyEngine` runs every rule in `topology.rules` in priority
   order, producing a `TopologyTree`.
5. `AdaptiveLayoutAlgorithm` assigns geometry to every node.
6. The selected `EdgeRouter` (`LaneTrack` / `GapFill` / `AStar`, picked
   per scope) injects waypoints to bend links and place link labels
   off-collision.
7. `RenderPolicy` decides icons, colors, and label templates.
8. `ZabbixSysmapRenderer` upserts the maps via the Zabbix API.

Maps carry a `[automap-managed]` marker in their description so cleanup
can safely remove only its own maps.

### `generate` — create test infrastructure

```
python -m zabbix_automap generate [OPTIONS]
```

| Option | Default | Description |
|--------|---------|-------------|
| `--config`, `-c` | `config.yaml` | Path to the YAML config |
| `--cleanup` | false | Remove generated hosts + maps |
| `--yes`, `-y` | false | Confirm destructive cleanup |
| `--seed`, `-s` | none | Legacy parameter (retained for parity; new generator is fully deterministic) |
| `--tag-prefix` | `test-` | Tag key marking generated hosts |

Walks `config.topology_spec` and dispatches each block to its registered
`PrimitiveFactory`. Hosts get tagged with `automap.primitive=<type>` so
the builder rules can reconstruct the same topology on round-trip.

`--cleanup --yes` removes both the generated hosts (filtered by
`--tag-prefix`) and any maps carrying the `[automap-managed]` marker.

### `metrics` — push synthetic metrics

```
python -m zabbix_automap metrics [OPTIONS]
```

| Option | Default | Description |
|--------|---------|-------------|
| `--config`, `-c` | `config.yaml` | Path to the YAML config |
| `--snapshot` | false | Push one metric snapshot |
| `--loop` | false | Push continuously |
| `--interval` | 60 | Seconds between pushes in `--loop` mode |
| `--seed` | 0 | Chaos level 0–100 (0 = healthy, 100 = max chaos) |
| `--tag-prefix` | `test-` | Tag key used to discover generated hosts |

Synthetic metrics exist for visual / builder tuning — they are NOT
production-quality data. `--snapshot` and `--loop` may be combined.

### `clean-test-state` — pure-API test-data cleanup

```
python -m zabbix_automap clean-test-state [OPTIONS]
```

| Option | Default | Description |
|--------|---------|-------------|
| `--config`, `-c` | `config.yaml` | Path to the YAML config |
| `--tag-prefix` | `test-` | Tag value prefix marking test hosts |

Deletes test-tagged hosts, marker-described maps, and orphan `Automap_*`
images via the Zabbix API. No Docker actions; safe to run at any time
against any environment. Useful between test runs without paying the
container-restart cost of a Docker volume reset.

`scripts/test clean-state` is the script wrapper around this command and
is the recommended way to invoke it during local development.

## Configuration reference

`config.example.yaml` is the canonical reference. Every section is a
pydantic model under `src/zabbix_automap/config/`.

### `source` — monitoring backend

```yaml
source:
  type: zabbix                 # registry key in SOURCES
  url: "https://zabbix.example.com"
  api_token: "your-token-here"
  # user: "Admin"
  # password: "zabbix"
```

`api_token` takes priority over user/password when both are set. At least
one auth method must be provided.

### `renderer` — map output backend

```yaml
renderer:
  type: zabbix_sysmap          # registry key in RENDERERS
  automap_name_prefix: "automap-"
  automap_description_marker: "[automap-managed]"
```

The marker is written into every map's description. `cleanup(marker)`
only removes maps carrying it — maps the user created by hand are never
touched.

### `enrichment` — metadata resolvers

`enrichment.resolvers` is a per-field list of resolver chains. Each
resolver tries its `sources` in order until one returns a value
(`multi: true` collects all of them).

```yaml
enrichment:
  resolvers:
    location:
      sources:
        - type: inventory_field
          field: location
        - type: default
          value: Unknown
    clients:
      sources:
        - type: tag_namespace
          tag: client
      multi: true
  peer_macros: ["{$AUTOMAP_PEER}", "{$AUTOMAP_PEER_2}"]
  peer_inventory_field: notes
```

The 8 built-in metadata source types:

| `type` | Reads | Default confidence |
|---|---|---|
| `inventory_field` | A Zabbix inventory field | 0.9 |
| `tag_namespace` | All values for a tag namespace (multi-valued) | 0.9 |
| `macro` | A user macro on the host | 0.8 |
| `host_group` | Maps host group → field value | 0.7 |
| `subnet_rule` | Maps interface IP → field value (CIDR matching) | 0.5 |
| `hostname_pattern` | Regex on `technical_name` → captured field | 0.4 |
| `yaml_override` | Local YAML overrides per host | 1.0 |
| `default` | Constant fallback | 0.1 |

See `docs/plugins.md` §2 to add a new metadata source.

### `topology` — rules to run

```yaml
topology:
  rules:
    - rule: initial_placement
      params:
        grouping_field_path: ["location", "city", "role"]
    - rule: dedicated_servers
    - rule: hypervisor.subnet_subblocks
    - rule: router.inner_placement
    - rule: internet.clouds
    - rule: internet.peer_links
    - rule: router.outer_connectivity
    - rule: localnet.placement
    - rule: router.subnet_references
    - rule: vpn_localnet_links
    - rule: metric_stamping
    - rule: host_metric_stamping
```

The engine sorts entries by each rule's registered `priority`, so list
order is informational only. `enabled: false` skips a rule without
removing it. The 12 built-ins are registered in
`src/zabbix_automap/topology/rules/__init__.py::RULES`.

### `topology_spec` — declarative test topology

Optional in production. Drives the `generate` command and (in declarative
mode) can scope topology rules to declared primitive instances.

```yaml
topology_spec:
  clients:
    - name: "demo-client"
      cities:
        - location: "Russia"
          city: "Moscow"
          blocks:
            - type: router
              peer_cities: ["SPb"]
              os_type: snmp
            - type: hypervisor_cluster
              mode: large
              vms_per_subnet: 5
  shared:
    - location: "Transit"
      city: "VPN-Hub"
      blocks:
        - type: router       # transit hub: targeted by others
```

Block types:

| `type` | Key fields | Creates |
|---|---|---|
| `router` | `index` (default 0), `peer_cities`, `os_type` (`linux`/`snmp`, default `linux`), `networks` | One router host; sets `{$AUTOMAP_PEER}` / `{$AUTOMAP_PEER_2}` … macros |
| `hypervisor_cluster` | `mode` (`small`/`large`/`shared`), `vms_per_subnet`, `subnet_count`, `internet_facing_vms`, `hypervisor_count` | One hypervisor + N VMs per subnet |
| `server_group` | `count`, `role`, `addressing` (`public`/`private`, default `public`), `vpn_localnet` | N server hosts. `addressing=public` allocates from `203.0.113.0/24` (TEST-NET-3) and creates a city-level `:edge` Internet cloud link; `addressing=private` keeps the private rack scenario. `vpn_localnet=<segment>` adds a dashed link to the matching localnet cloud (or the serving router if the cloud isn't created). When `count > 1`, hosts are grouped in a `Dedicated <Role>s` container. |

### `render_policy` — visual rules

```yaml
render_policy: {}             # use built-in defaults
```

Or override:

```yaml
render_policy:
  automap_marker: "[automap-managed]"
  icons:
    by_role:
      router: "Router"
      hypervisor: "Server (Cloud)"
    fallback: "Server"
  element_rules:
    - name: highlight_problem_clients
      match_tag_key: status
      match_tag_value: critical
      visual:
        background_color: "#ff0000"
        label_template: "[!] ${label}"
  link_rules:
    - name: dashed_internet
      match_target_node_type: internet
      visual:
        style: dashed
```

### `output` — which maps to produce

```yaml
output:
  per_client_maps: true        # one map per discovered client (multi-tenant)
  admin_overview: true         # one combined map with every host
  unscoped_map: false          # legacy single global "all hosts" map
```

All three are independent — turn on the views you want. Per-client +
admin is the recommended multi-tenant default.

## Multi-tenant client mode

Hosts are tagged with `client:<name>` (configurable via the `clients`
resolver in `enrichment.resolvers`). `ClientScope` filters the enriched
host list once per discovered client, runs the same pipeline against the
filtered list, and emits one map per client.

When to use:

- You operate infrastructure for multiple tenants in the same Zabbix.
- You want each tenant to see only their own hosts.
- You also want an admin map showing everything.

The same `RenderPolicy` is applied to every map so the visual style is
consistent between scopes.

## Common configurations

### Single-tenant infra

```yaml
output:
  per_client_maps: false
  admin_overview: false
  unscoped_map: true            # one global "all hosts" map
```

### Multi-tenant managed-services provider

```yaml
enrichment:
  resolvers:
    clients:
      sources:
        - type: tag_namespace
          tag: client
      multi: true

output:
  per_client_maps: true
  admin_overview: true
  unscoped_map: false
```

### Demo / local dev with the generator

Use `config.example.yaml` as-is — it ships with a complete
`topology_spec` covering three cities and a `demo-client` tenant. Run
`scripts/demo` for a one-shot end-to-end demo.

## Troubleshooting

**`Config file not found`** — pass the correct path with `--config`.

**`source config requires api_token or both user and password`** — check
the `source` section in your config; at least one auth method must be
set.

**Maps not appearing** — verify the `[automap-managed]` marker is in the
description of any pre-existing map you expect to update; if not, the
renderer treats it as user-managed and skips it. Inspect the log output
at `INFO` level: `Rendered N maps` should match expectations.

**Hosts missing from a map** — the host is missing a field your
topology rule expected. Check the host's `EnrichedHost` provenance via
DEBUG logging or by adding a test against `FakeMonitoringSource`.

**Gateway not linked** — the host needs at least one of the configured
`peer_macros` set to a peer hostname (e.g. `{$AUTOMAP_PEER}=spb-rtr01`),
or `peer_inventory_field` populated.

**Per-client map empty** — that client has no hosts tagged with
`client:<name>`. Either add the tag or change the `clients` resolver to
read from a different source (host group, inventory field, …).

**Cleanup didn't remove a map I expected** — the map's description
doesn't contain `automap_description_marker`. By design, the renderer
never deletes maps it can't prove it created. Set the marker manually if
you need to adopt an existing map.
