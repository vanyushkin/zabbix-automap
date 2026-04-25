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
- `ruff` — linter + formatter
- `mypy` — type checking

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
| `generator/` | Create test data in Zabbix | Map building |
| `config/` | Load and validate YAML | Business logic |

### Key data structures

```python
HierarchyNode(id, label, node_type, children, metadata, x, y, width, height)
TopologyLink(source_id, target_id, in_item_id, out_item_id)
```

Node types: `container` | `host` | `gateway` | `internet`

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

## Project Commands

```bash
# Run maps build
.venv/bin/python -m zabbix_automap map --config config.yaml

# Generate test data
.venv/bin/python -m zabbix_automap generate --config config.yaml --preset datacenter

# Clean up test data
.venv/bin/python -m zabbix_automap generate --config config.yaml --cleanup

# Tests
.venv/bin/pytest tests/unit/             # no Zabbix needed
.venv/bin/pytest tests/integration/      # requires local Zabbix

# Lint + format
.venv/bin/ruff check .
.venv/bin/ruff format .
.venv/bin/mypy .
```

## Configuration

See `config.example.yaml`. Key sections:
- `zabbix` — connection (token-first auth, fallback to user/password)
- `map` — output map settings, drill-down vs global
- `grouping` — strategy (`inventory` or `hostgroup`) + hierarchy levels
- `connectivity` — gateway group, peer resolution, throughput items
- `layout` — padding, sizes
- `generator` — test data settings

## Design Decisions

- **Containers, not lines**: maps use nested Shape rectangles, not force-directed graphs.
  Hosts never connect directly to each other.
- **Token-first auth**: `api_token` takes priority over `user`/`password` if both are set.
- **Peer resolution order**: `{$AUTOMAP_PEER}` macro → `peer_inventory_field` → Internet node.
- **Idempotent runs**: re-running updates existing maps in place, never duplicates.
- **Zabbix isolation**: `collector/` and `renderer/` are the only Zabbix-aware modules.
  `builder/` and `layout/` are monitoring-system-agnostic by design.

## Testing Conventions

- Unit tests mock the Zabbix API at the `collector` boundary — never inside `builder`/`layout`.
- Integration tests use a local Zabbix 7.x instance (see `tests/integration/README.md`).
- Each strategy in `builder/strategies/` must have its own unit test file.
- Generator presets are tested via integration tests only.
