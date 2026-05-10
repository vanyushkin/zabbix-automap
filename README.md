# zabbix-automap

CLI tool that auto-generates and maintains Zabbix network maps from host
metadata. The codebase is structured as a layered, plugin-extensible
pipeline so the topology rules, layout, visual policy, and render target
can each be swapped independently.

## Features

- **Layered pipeline** — `MonitoringSource → Enrichment → ClientScope →
  TopologyEngine → Layout → EdgeRouter → RenderPolicy → MapRenderer`, every
  boundary typed and statically checked by mypy in strict mode.
- **Plugin extension points** — nine `Protocol` classes
  (`MonitoringSource`, `MetadataSource`, `TopologyRule`, `MapRenderer`,
  `PrimitiveFactory`, `EdgeRouter`, `LayoutSearchStrategy`,
  `LayoutAlgorithm`, `Calibrator`); six are wired through one-line
  registries (`SOURCES`, `RENDERERS`, `RULES`, `FACTORIES`, `ROUTERS`,
  `SEARCHES`). New plugins are typically a single file.
- **Multi-tenant** — `ClientScope` slices the same enriched-host list per
  client to produce per-tenant maps plus an admin overview, with a single
  consistent visual style across them.
- **Topology-driven test data** — declarative `topology_spec` in YAML
  drives the generator; the same vocabulary (`RouterPrimitive`,
  `HypervisorClusterPrimitive`, `ServerGroupPrimitive`) is what builder
  rules detect on round-trip.
- **Idempotent maps** — every map carries an `[automap-managed]` marker;
  re-running updates in place, cleanup only deletes maps it created.
- **Provenance everywhere** — every resolved field, node, and link
  carries a source / confidence / applied-rules trail.

## Requirements

- Python 3.11+
- Zabbix 7.x (tested with 7.2)

## Quick start

```bash
git clone <repo>
cd zabbix-automap

# Install (editable; dev extras include all QA tools)
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
.venv/bin/pip install -e ".[dev]"

# Configure
cp config.example.yaml config.yaml
$EDITOR config.yaml                # set source.url + source.api_token

# Build maps
.venv/bin/python -m zabbix_automap map --config config.yaml
```

For a fully self-contained demo against a local Zabbix Docker stack:

```bash
scripts/demo
```

This brings up Zabbix, generates test infrastructure from `topology_spec`,
pushes synthetic metrics, builds the maps, and tears down on Ctrl+C.

## CLI reference

| Command | Purpose |
|---|---|
| `python -m zabbix_automap map` | Run the full pipeline and upsert maps |
| `python -m zabbix_automap generate` | Create test infrastructure per `topology_spec` |
| `python -m zabbix_automap generate --cleanup --yes` | Remove generated hosts + automap-managed maps |
| `python -m zabbix_automap metrics --snapshot` | Push one synthetic metrics snapshot |
| `python -m zabbix_automap metrics --loop --interval 60` | Push metrics continuously |
| `python -m zabbix_automap clean-test-state` | Pure-API cleanup of test-tagged hosts, marker maps, and orphan images (no Docker) |

Full option reference: [docs/user-guide.md](docs/user-guide.md).

## Configuration

`config.example.yaml` is the canonical reference. Top-level sections
mirror `AppConfig` (`src/zabbix_automap/config/app.py`):

- `source` — monitoring backend selection + connection
- `renderer` — map renderer backend selection
- `enrichment` — per-field metadata resolver chains
- `topology` — topology rules to run
- `topology_spec` — optional declarative topology for the generator
- `render_policy` — visual rules (icons, colors, labels)
- `output` — per-client / admin / unscoped map toggles

## Documentation

| Document | Contents |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Pipeline diagram, layer responsibilities, plugin extension points |
| [docs/contracts.md](docs/contracts.md) | Reference for every typed contract (`RawHostFacts`, `EnrichedHost`, `TopologyTree`, `RenderPlan`, …) |
| [docs/plugins.md](docs/plugins.md) | Copy-paste authoring guide for the primary plugin Protocols (`EdgeRouter`, `LayoutAlgorithm`, `Calibrator` are covered in `architecture.md`) |
| [docs/user-guide.md](docs/user-guide.md) | Install, configure, run; full `AppConfig` reference |
| [docs/developer-guide.md](docs/developer-guide.md) | Contributor onboarding, testing strategy, no-suppressions hard rule |

## Running tests

```bash
.venv/bin/pytest tests/unit/                  # no Docker
.venv/bin/pytest tests/integration/           # Docker stack auto-managed
scripts/qa                                 # full QA gate before merging
```

`scripts/qa` runs ruff + mypy + pylint + bandit + vulture + deptry +
pip-audit + pytest (with `--cov-fail-under=90`). All gates must pass for
a merge.

## License

MIT
