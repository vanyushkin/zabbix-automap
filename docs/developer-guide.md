# Developer Guide

## Setup

```bash
git clone <repo>
cd zabbix-automap

python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

The `.venv` directory is gitignored. All dev tools (`pytest`, `ruff`, `mypy`) are available inside the activated venv.

---

## Project layout

```
zabbix_automap/
├── main.py                    # CLI entry point (typer)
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
    ├── metadata.py            # Deterministic fake host metadata
    ├── cleanup.py             # Delete generated hosts/maps
    └── presets/
        ├── datacenter.py      # 4-city topology preset
        ├── flat.py            # Single-group preset
        └── mixed.py           # Datacenter + flat combined

tests/
├── conftest.py                # make_host() factory function
├── unit/
│   ├── builder/               # test_graph.py, test_strategies.py
│   ├── collector/             # test_zabbix_collector.py
│   ├── config/                # test_schema.py, test_loader.py
│   ├── generator/             # test_factory.py, test_metadata.py, test_presets.py
│   ├── layout/                # test_engine.py (includes Hypothesis property tests)
│   └── renderer/              # test_zabbix_sysmap.py
└── integration/
    ├── README.md
    ├── conftest.py            # Session-scoped fixtures, skip if env vars absent
    ├── test_generator.py
    └── test_pipeline.py
```

---

## Running tests

### Unit tests

No Zabbix connection required. Zabbix API is mocked at the `collector` boundary.

```bash
pytest tests/unit/ -v
```

### Integration tests

Require `ZABBIX_URL` and `ZABBIX_TOKEN` environment variables pointing at a live Zabbix 7.x instance.

```bash
# Start a local Zabbix 7.2 stack via Docker
docker compose -f docker-compose.test.yml up -d
# Wait ~60 seconds for services to become healthy

# Create an API token at http://localhost:8080 (Admin/zabbix)
# Administration → API tokens → Create

export ZABBIX_URL=http://localhost:8080
export ZABBIX_TOKEN=<token>

pytest tests/integration/ -v

# Tear down
docker compose -f docker-compose.test.yml down -v
```

Integration tests skip automatically when the env vars are absent.

### All QA gates

```bash
ruff check .
ruff format --check .
mypy .
pytest tests/unit/
```

All four must pass before merging. `ruff format` (without `--check`) auto-fixes formatting.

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
- Generator presets are covered by integration tests only.

---

## Adding a grouping strategy

1. Create `zabbix_automap/builder/strategies/<name>.py`.
2. Subclass `GroupingStrategy` and implement `get_path(host: RawHost) -> list[str]`.
3. Register it in `builder/graph.py` in `_make_strategy()`.
4. Add `"<name>"` to the `Literal` type in `GroupingConfig.strategy` in `config/schema.py`.
5. Write a test file `tests/unit/builder/test_<name>_strategy.py`.

---

## Adding a generator preset

1. Create `zabbix_automap/generator/presets/<name>.py`.
2. Implement a class with a `generate(host_count: int, tag_prefix: str) -> list[str]` method that returns created host IDs.
3. Register it in `main.py` in the `preset_classes` dict.
4. Add `"<name>"` to the `Literal` in `GeneratorConfig.preset` in `config/schema.py`.
5. Cover it with an integration test.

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
