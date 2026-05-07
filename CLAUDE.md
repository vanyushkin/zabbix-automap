# zabbix-automap

CLI tool that automatically generates and maintains Zabbix network maps based on host
inventory fields, host groups, and macros. Produces hierarchical drill-down maps and a
single global map.

## Tech Stack

- Python 3.11+
- `zabbix-utils` — Zabbix API client (official Zabbix SIA library)
- `pydantic` v2 — config validation
- `pyyaml` — YAML parsing
- `typer` — CLI
- `faker` — test data generation
- `pytest` — testing
- `pytest-playwright` / `playwright` (Chromium) — visual integration tests
- `ruff` — linter + formatter
- `mypy` — type checking (strict; `zabbix-utils` covered by `stubs/`)
- `pylint` — deep static analysis (10/10 target; config in `pyproject.toml`)

## Architecture

```
YAML config → Collector → Builder → Layout → Renderer → Zabbix sysmaps
```

Each layer has a single responsibility and passes a typed data structure to the next.
The `HierarchyNode` tree is the only data structure crossing layer boundaries.

### Module responsibilities

| Module | Does | Does NOT |
|---|---|---|
| `collector/` | Fetch raw data from Zabbix API | Topology logic, no filtering |
| `builder/` | Build `HierarchyTree` from raw data | API calls, layout math |
| `layout/` | Compute x,y,width,height for nodes | Zabbix-specific logic |
| `renderer/` | Translate tree to Zabbix sysmap API calls | Topology decisions |
| `generator/` | Create test hosts/groups in Zabbix | Map building |
| `generator/presets/topology.py` | `TopologyBuilder`: reads `topology:` from config, dispatches to blocks | API calls (delegates to `ZabbixFactory`) |
| `generator/topology/` | Composable host-generation blocks (`GenerateContext`, blocks) | API calls (delegates to `ZabbixFactory`) |
| `generator/metrics/` | Push synthetic metric values to generated hosts | Map building, host creation |
| `generator/templates/` | Import/export synthetic Zabbix templates | Host creation, metrics |
| `config/` | Load and validate YAML | Business logic |

### Key data structures

```python
HierarchyNode(id, label, node_type, children, metadata, x, y, width, height)
TopologyLink(source_id, target_id, in_item_id, out_item_id)
```

Node types: `container` | `host` | `gateway` | `internet` | `localnet`

## Python Environment

**Always use `.venv` for all Python commands.** Never use system `python`, `pytest`, `ruff`, or `mypy` — they may resolve to the wrong version or miss installed packages.

```bash
# Activate once per shell session
source .venv/bin/activate

# Or invoke directly without activating
.venv/bin/python -m zabbix_automap map --config config.yaml
.venv/bin/pytest tests/unit/
.venv/bin/ruff check .
.venv/bin/mypy .
```

To recreate the venv from scratch:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

## Scripts

Convenience wrappers live in `scripts/`. All scripts are executable and resolve the
project root automatically, so they can be called from any directory.

| Script | Purpose |
|---|---|
| `scripts/demo.sh [args]` | Full demo: start stack → generate data → build maps; Ctrl+C cleans up |
| `scripts/stack-up.sh` | Start Zabbix Docker stack, wait until API is ready |
| `scripts/stack-down.sh` | Stop and remove the stack (including volumes) |
| `scripts/map.sh [args]` | Build network maps (`--config`, `--dry-run` forwarded) |
| `scripts/generate.sh [args]` | Generate test hosts from topology config (`--seed`) |
| `scripts/cleanup.sh [args]` | Remove generated test data from Zabbix |
| `scripts/test-unit.sh [args]` | Unit tests — no Docker needed |
| `scripts/test-integration.sh [args]` | Integration tests — Docker stack managed automatically |
| `scripts/test-visual.sh [args]` | Playwright visual tests + auto-open screenshots |
| `scripts/check.sh` | Lint + format-check + typecheck + unit tests |
| `scripts/qa.sh` | Static analysis only (ruff + mypy + pylint) |
| `scripts/fix.sh` | Auto-fix lint violations and reformat code |

## Project Commands (raw)

```bash
# Run maps build
.venv/bin/python -m zabbix_automap map --config config.yaml

# Generate test data from topology defined in config.yaml
.venv/bin/python -m zabbix_automap generate --config config.yaml

# Clean up test data
.venv/bin/python -m zabbix_automap generate --config config.yaml --cleanup --yes

# Tests
.venv/bin/pytest tests/unit/             # no Zabbix needed
.venv/bin/pytest tests/integration/      # requires Docker (stack managed automatically)

# Lint + format + type check + deep static analysis
.venv/bin/ruff check .
.venv/bin/ruff format .
.venv/bin/mypy .
.venv/bin/pylint src/zabbix_automap
```

## Configuration

See `config.example.yaml`. Key sections:
- `zabbix` — connection (token-first auth, fallback to user/password)
- `map` — output map settings, drill-down vs global
- `grouping` — strategy (`inventory` or `hostgroup`) + hierarchy levels
- `connectivity` — gateway group, peer resolution, throughput items
- `layout` — padding, sizes
- `generator` — topology definition and metrics settings

### generator.topology block types

| type | Key fields | Creates |
|---|---|---|
| `router` | `index` (default 0), `peer_cities`, `os_type` (`linux`/`snmp`, default `linux`) | Router host; sets `{$AUTOMAP_PEER}` / `{$AUTOMAP_PEER_2}` … |
| `hypervisor_cluster` | `mode` (small/large/shared), `vms_per_subnet`, `subnet_count` | Hypervisor + N VMs per subnet |
| `server_group` | `count` | N generic server hosts |

## Design Decisions

- **Containers, not lines**: maps use nested Shape rectangles, not force-directed graphs.
  Hosts never connect directly to each other.
- **Adaptive layout**: `AdaptiveLayoutEngine` selects the largest Zabbix icon size (24–128 px)
  that avoids overlap, then scales to fill the canvas — scale may exceed 1.0 for small
  topologies.  `map.auto_size: true` sets canvas = content dimensions, scale = 1.0 always.
- **Token-first auth**: `api_token` takes priority over `user`/`password` if both are set.
- **Peer resolution order**: `{$AUTOMAP_PEER}` macro → `{$AUTOMAP_PEER_2}` … → `peer_inventory_field` → Internet node.
- **Idempotent runs**: re-running updates existing maps in place, never duplicates.
- **Zabbix isolation**: `collector/` and `renderer/` are the only Zabbix-aware modules.
  `builder/` and `layout/` are monitoring-system-agnostic by design.
- **Type stubs**: `stubs/zabbix_utils/` provides hand-written `.pyi` stubs so mypy runs
  in strict mode without `# type: ignore` sprinkled through the source.
- **Topology-driven generator**: `generator.topology` in `config.yaml` is the single source
  of truth for test infrastructure. New city/block combinations require no Python changes —
  only config changes. New block *types* require adding a model to `config/schema.py` and a
  branch in `TopologyBuilder._make_block()`.

## Testing Conventions

- Unit tests mock the Zabbix API at the `collector` boundary — never inside `builder`/`layout`.
- Integration tests spin up a Zabbix 7.x Docker stack automatically (see `tests/integration/README.md`).
- Each strategy in `builder/strategies/` must have its own unit test file.
- `TopologyBuilder` is unit-tested with mocked `ZabbixFactory`; full integration is in `test_generator.py`.
- Visual tests (`test_visual.py`) use Playwright (Chromium) to validate rendered maps via
  DOM assertions and save screenshots to `tests/integration/screenshots/` for inspection.
