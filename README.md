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
- **Multi-variant rendering** — same topology can render at multiple canvas
  sizes (office monitor, ultrawide, wall display); each variant honours its
  own canvas dimensions and `canvas_strategy` (fit-to-screen vs fit-to-content).
- **Observability tooling** — `doctor` (heuristic health check),
  `explain` (per-axis scoring breakdown + `--what-if`),
  `sensitivity` (auto-perturbation), and `visual-diff` (SSIM regression).
- **Topology-driven test data** — declarative `topology_spec` in YAML
  drives the generator; the same vocabulary (`RouterPrimitive`,
  `HypervisorClusterPrimitive`, `ServerGroupPrimitive`) is what builder
  rules detect on round-trip.
- **Idempotent maps** — every map carries an `[automap-managed]` marker;
  re-running updates in place, cleanup only deletes maps it created.
- **Provenance everywhere** — every resolved field, node, and link
  carries a source / confidence / applied-rules trail.
- **Hard-error metrics** — `child_overflow_penalty`,
  `host_outside_container_penalty`, `scale_floor_penalty` fire as ERROR
  in `doctor` when layout produces invalid geometry — caught before merge.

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
.venv/bin/zabbix-automap map --config config.yaml

# Validate config without API calls
.venv/bin/zabbix-automap map --config config.yaml --dry-run

# Debug visual quality
.venv/bin/zabbix-automap doctor config.yaml      # health-check + suggestions
.venv/bin/zabbix-automap explain config.yaml     # detailed score breakdown
```

For a fully self-contained demo against a local Zabbix Docker stack:

```bash
scripts/demo
```

This brings up Zabbix, generates test infrastructure from `topology_spec`,
pushes synthetic metrics, builds the maps, and tears down on Ctrl+C.

## CLI reference

### Pipeline

| Command | Purpose |
|---|---|
| `zabbix-automap map --config X` | Run the full pipeline and upsert maps |
| `zabbix-automap map --config X --dry-run` | Validate end-to-end without API calls (`--json` for tooling) |
| `zabbix-automap generate --config X` | Create test infrastructure per `topology_spec` |
| `zabbix-automap generate --cleanup --yes` | Remove generated hosts + automap-managed maps |
| `zabbix-automap metrics --snapshot` | Push one synthetic metrics snapshot |
| `zabbix-automap metrics --loop --interval 60` | Push metrics continuously |
| `zabbix-automap clean-test-state` | Pure-API cleanup of test-tagged hosts, marker maps, and orphan images (no Docker) |

### Observability (per-fixture diagnostics)

| Command | Purpose |
|---|---|
| `zabbix-automap doctor <fixture>` | Heuristic health check + suggested knob adjustments |
| `zabbix-automap explain <fixture>` | Per-map scoring breakdown by axis (`--what-if "knob=val"` for hypotheticals) |
| `zabbix-automap sensitivity <fixture>` | Perturb each knob ±50%, rank by impact |
| `zabbix-automap calibrate` | Closed-loop weight calibration (random / grid / Bayesian) |

### Scripts (auxiliary tooling)

| Script | Purpose |
|---|---|
| `scripts/visual-diff` | SSIM regression diff between `latest/` and `golden/` screenshots (`--update` to rebaseline) |
| `scripts/scoring-correlation` | Pearson correlation matrix between calibration knobs (analytical) |
| `scripts/regen-scoring-knobs-doc` | Regenerate auto-managed sections of `docs/scoring-knobs.md` |

Full option reference: [docs/user-guide.md](docs/user-guide.md).

## Configuration

`config.example.yaml` is the canonical reference. Top-level sections
mirror `AppConfig` (`src/zabbix_automap/config/app.py`):

- `source` — monitoring backend selection + connection. Optional
  `host_filter_tag` (e.g. `"automap."`) restricts pipeline to hosts carrying
  that tag prefix — useful for scoping to managed hosts in production.
- `renderer` — map renderer backend selection
- `enrichment` — per-field metadata resolver chains
- `topology` — topology rules to run
- `topology_spec` — optional declarative topology for the generator
- `render_policy` — visual rules (icons, colors, labels)
- `output` — per-client / admin / unscoped map toggles. `per_scope_layout_search`
  accepts inline overrides or a `variants:` list. Each variant may set its own
  `canvas`, `strategy`, `weights`, and `canvas_strategy: fit_to_content | fit_to_screen`.

Pipeline emits a canvas-size warning at startup if any configured canvas is
smaller than estimated minimum from `topology_spec` — surfaces issues
proactively before runtime overflow.

## Documentation

| Document | Contents |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Pipeline diagram, layer responsibilities, plugin extension points |
| [docs/contracts.md](docs/contracts.md) | Reference for every typed contract (`RawHostFacts`, `EnrichedHost`, `TopologyTree`, `RenderPlan`, …) |
| [docs/plugins.md](docs/plugins.md) | Copy-paste authoring guide for the primary plugin Protocols |
| [docs/user-guide.md](docs/user-guide.md) | Install, configure, run; full `AppConfig` reference |
| [docs/developer-guide.md](docs/developer-guide.md) | Contributor onboarding, testing strategy, no-suppressions hard rule |
| [docs/observability.md](docs/observability.md) | `doctor` / `explain` / `sensitivity` workflow + metric semantics history |
| [docs/scoring-knobs.md](docs/scoring-knobs.md) | Per-knob cheatsheet (visual symptoms, default, range, sensitivity) |
| [docs/calibration-reports/](docs/calibration-reports/) | Historical calibration findings (Phase J/K/M) |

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
