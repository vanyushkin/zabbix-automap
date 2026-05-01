# Developer Guide

## Setup

```bash
git clone <repo>
cd zabbix-automap

python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
.venv/bin/playwright install chromium
```

The `.venv` directory is gitignored. All dev tools (`pytest`, `ruff`, `mypy`) are available inside the activated venv.

---

## Project layout

```
src/zabbix_automap/
├── main.py                    # CLI entry point (typer): map, generate, metrics commands
├── models.py                  # Core data structures (RawHost, HierarchyNode, …)
├── config/
│   ├── schema.py              # Pydantic config models
│   └── loader.py              # YAML → AppConfig
├── collector/
│   └── zabbix.py              # Zabbix API → list[RawHost]
├── builder/
│   ├── graph.py               # build_tree() — topology logic
│   └── strategies/
│       ├── base.py            # GroupingStrategy ABC
│       ├── inventory.py       # InventoryStrategy
│       └── hostgroup.py       # HostGroupStrategy
├── layout/
│   └── engine.py              # Box-packing layout
├── renderer/
│   └── zabbix_sysmap.py       # HierarchyTree → Zabbix sysmap API calls
└── generator/
    ├── factory.py             # ZabbixFactory (low-level host creation)
    ├── metadata.py            # Deterministic fake host metadata + OS type
    ├── cleanup.py             # Delete generated hosts/maps
    ├── presets/
    │   └── topology.py        # TopologyBuilder: YAML-driven host generation
    ├── topology/
    │   ├── base.py            # GenerateContext dataclass + TopologyBlock protocol
    │   ├── hypervisor_cluster.py  # HypervisorCluster block (small/large/shared modes)
    │   ├── ip_pool.py         # Deterministic IP address allocation
    │   ├── router.py          # RouterNode block
    │   └── server_group.py    # ServerGroup block
    ├── metrics/
    │   ├── scenario.py        # ScenarioEngine: seed → per-host chaos scenario
    │   ├── schema.py          # OS-keyed constants (partitions, interfaces, ranges)
    │   ├── pusher.py          # MetricsPusher: create trapper items + history.push
    │   └── template_manager.py  # Import synthetic YAML templates into Zabbix
    └── templates/
        ├── linux_synthetic.yaml    # Bundled Linux template (agent items → trapper)
        ├── windows_synthetic.yaml  # Bundled Windows template
        └── export_templates.py     # Dev script: regenerate YAML from live Zabbix

tests/
├── conftest.py                # make_host() factory function
├── unit/
│   ├── builder/               # test_graph.py, strategies/
│   ├── collector/             # test_zabbix.py
│   ├── config/                # test_schema.py, test_loader.py
│   ├── generator/             # test_metadata.py, test_pusher.py, test_scenario.py,
│   │                          #   test_template_manager.py, test_topology_blocks.py,
│   │                          #   test_ip_pool.py, test_topology_builder.py
│   ├── layout/                # test_engine.py (includes Hypothesis property tests)
│   └── renderer/              # test_zabbix_sysmap.py
└── integration/
    ├── README.md
    ├── conftest.py            # Docker lifecycle + credential fixtures
    ├── screenshots/           # PNG outputs (gitignored)
    ├── test_generator.py      # TopologyBuilder + cleanup integration tests
    ├── test_pipeline.py       # Full pipeline + metrics snapshot test
    └── test_visual.py         # Playwright visual tests
```

---

## Running tests

### Unit tests

No Zabbix connection required. Zabbix API is mocked at the `collector` boundary.

```bash
pytest tests/unit/ -v
```

### Integration tests

Docker must be running. The test suite manages the Zabbix stack automatically.

```bash
pytest tests/integration/ -v
```

After the run, screenshots are saved to `tests/integration/screenshots/` for visual inspection.

Override defaults with env vars if needed (e.g. for a non-Docker Zabbix):

```bash
ZABBIX_URL=https://zabbix.example.com ZABBIX_TOKEN=mytoken pytest tests/integration/ -v
```

### All QA gates

```bash
ruff check .
ruff format --check .
mypy .
pylint src/zabbix_automap
pytest tests/unit/
```

All five must pass before merging. `ruff format` (without `--check`) auto-fixes formatting. `scripts/check.sh` runs all gates in one shot.

---

## Code style

- **Python 3.11+** syntax throughout; `from __future__ import annotations` at the top of every module.
- **mypy strict** — no implicit `Any`, all functions annotated.
- **ruff** — E, F, I, UP, B, SIM rule sets; line length 100.
- **No comments** unless the *why* is non-obvious. Well-named identifiers carry the what.
- **No docstrings** on internal functions.

---

## Testing conventions

- Unit tests mock Zabbix at the `collector` boundary — never mock internals of `builder` or `layout`.
- Use `make_host()` from `tests/conftest.py` to construct `RawHost` instances in tests.
- Each strategy in `builder/strategies/` has its own test file.
- `layout/` tests include Hypothesis property tests asserting no-overlap and children-within-parent invariants.
- `TopologyBuilder` is covered by unit tests with mocked `ZabbixFactory`; its full integration is verified by `tests/integration/test_generator.py`.
- `MetricsPusher` and `ScenarioEngine` are unit-tested with `MagicMock` at the `zapi` boundary; `_ensure_metric_items` helpers and scenario logic are verified directly.
- `TemplateManager` is unit-tested with `MagicMock`; note that `configuration.import` is a Python keyword and must be accessed via `getattr`.

---

## Adding a grouping strategy

1. Create `src/zabbix_automap/builder/strategies/<name>.py`.
2. Subclass `GroupingStrategy` and implement `get_path(host: RawHost) -> list[str]`.
3. Register it in `src/zabbix_automap/builder/graph.py` in `_make_strategy()`.
4. Add `"<name>"` to the `Literal` type in `GroupingConfig.strategy` in `config/schema.py`.
5. Write a test file `tests/unit/builder/test_<name>_strategy.py`.

---

## Adding a topology block type

New block types extend the generator without changing any Python outside `config/schema.py` and
`generator/presets/topology.py`.

1. Create `src/zabbix_automap/generator/topology/<name>.py` implementing the `TopologyBlock` protocol
   (`generate(ctx: GenerateContext) -> list[str]`).
2. Add a Pydantic model `<Name>BlockConfig` to `config/schema.py` with `type: Literal["<name>"]`
   and add it to the `BlockConfig` discriminated union.
3. Add an `isinstance` branch for the new config model in `TopologyBuilder._make_block()` in
   `generator/presets/topology.py`.
4. Write a unit test in `tests/unit/generator/test_topology_blocks.py` covering the new block.

Users can then reference `type: <name>` in `config.yaml` under any city's `blocks:` list.

---

## Committing

- Run all QA gates before committing.
- Commit messages: `<type>: <short description>` (feat, fix, refactor, test, chore, docs).
- Keep commits small and focused — one logical change per commit.

---

## Architecture constraints

- **Only `collector/` and `renderer/` import `zabbix_utils`.**  `builder/` and `layout/` must remain monitoring-system-agnostic.
- **`HierarchyTree` is the only data structure crossing layer boundaries.** No `RawHost` objects in the renderer; no Zabbix IDs in the layout engine.
- **`builder/` does not perform API calls.** All Zabbix data must arrive via `list[RawHost]`.
- **`layout/` does not know about Zabbix.** Coordinates are plain integers.

Violating these constraints breaks the testability and layering guarantees of the pipeline.
