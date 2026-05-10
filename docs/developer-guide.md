# Developer Guide

Onboarding for contributors. This document is intentionally short — the
architectural model and authoring details live elsewhere; this is the map.

## Where to start

Read these three docs in order:

1. [`docs/architecture.md`](architecture.md) — the layered pipeline and what
   each layer does. ~190 lines.
2. [`docs/contracts.md`](contracts.md) — every typed dataclass / pydantic
   model that flows between layers. Reference doc; skim once, return often.
3. [`docs/plugins.md`](plugins.md) — copy-paste authoring guide for the six
   primary plugin Protocols (`MonitoringSource`, `MetadataSource`,
   `TopologyRule`, `MapRenderer`, `PrimitiveFactory`,
   `LayoutSearchStrategy`). The `EdgeRouter` Protocol is a seventh
   extension point — see `architecture.md` for its registry.

`CLAUDE.md` at the repo root is the operational summary (commands, scripts,
QA gates) and is the canonical source of truth for tooling.

## Local development setup

```bash
git clone <repo>
cd zabbix-automap

python3 -m venv .venv
source .venv/bin/activate
.venv/bin/pip install -e ".[dev]"
.venv/bin/playwright install chromium
```

**Always use `.venv/bin/`** — never the system `python`, `pytest`, `ruff`, or
`mypy`. The dev extras pin the exact tool versions used in CI.

Verify:

```bash
.venv/bin/pytest tests/unit/ -q
.venv/bin/ruff check src tests
.venv/bin/mypy src tests
```

If any of those fail on a fresh checkout, the setup is broken — do not start
working until it's green.

## The pipeline at a glance

```
AppConfig
    → ZabbixMonitoringSource         (sources/)
    → MetadataEnricher               (enrichment/)
    → ClientScope                    (client_scope.py)
    → TopologyEngine                 (topology/)
    → AdaptiveLayoutAlgorithm        (layout/, scored by layout/search/)
    → EdgeRouter                     (routing/  — LaneTrack / GapFill / AStar)
    → RenderPolicy                   (render_policy/)
    → ZabbixSysmapRenderer           (renderers/)
```

`Pipeline` (`src/zabbix_automap/pipeline.py`) is the only orchestrator. The
CLI (`main.py`) constructs `Pipeline(cfg, zapi=...)` and calls `.run()`.
Tests construct it with `source=FakeMonitoringSource(...)` for hermetic
coverage with no Docker.

See `docs/architecture.md` for the full diagram and per-layer
responsibilities.

## How to add a topology rule

Full walkthrough in `docs/plugins.md` §1. Quick checklist:

1. New file under `src/zabbix_automap/topology/rules/<name>.py`.
2. Class with `name: str`, `priority: int`, `description: str`,
   `applies_to(hosts) -> bool`, `execute(ctx, params) -> None`.
3. Pydantic `Params` model for config-driven parameters.
4. Register in `topology/rules/__init__.py::RULES` and
   `pipeline.py::_PARAMS_FOR`.
5. Mirror unit test in `tests/unit/topology/rules/test_<name>.py`.

The rule mutates the `TopologyTree` via the `TopologyContext` DSL — never by
poking nodes directly.

## How to add a metadata source

Full walkthrough in `docs/plugins.md` §2. Quick checklist:

1. New file under `src/zabbix_automap/enrichment/sources/<name>.py`.
2. Class with `type_name: str`, `default_confidence: float`,
   `resolve(host) -> ResolvedField[object] | None`.
3. For YAML-driven configuration: add a config model to
   `config/enrichment.py` and a builder lambda in
   `pipeline.py::_METADATA_SOURCE_BUILDERS`.
4. Mirror unit test in `tests/unit/enrichment/sources/test_<name>.py`.

A resolver chain returns the first non-`None` value (or all of them when
`multi: true`).

## How to add a primitive factory

Full walkthrough in `docs/plugins.md` §3. Quick checklist:

1. Extend `contracts/primitives.py` with the new
   `TopologyPrimitive` subclass and add it to
   `TopologyPrimitiveUnion`.
2. New factory under
   `src/zabbix_automap/generator/factories/<name>.py` implementing
   `PrimitiveFactory`.
3. Register in `generator/factories/__init__.py::FACTORIES`.
4. Add a matching `TopologyRule` so the builder can reconstruct the
   primitive from its tags on round-trip.
5. Mirror tests under `tests/unit/generator/factories/`.

The factory MUST stamp `automap.primitive=<type>` on every host it creates —
that's the contract that makes round-trip detection work.

## How to add a monitoring source / renderer

Full walkthrough in `docs/plugins.md` §4 and §5. Quick checklist:

- `MonitoringSource` — implement `fetch_hosts`, `fetch_items`,
  `resolve_macro`, `health_check`. Register in
  `sources/__init__.py::SOURCES`. Pass via `Pipeline(cfg, source=...)` for
  ad-hoc use.
- `MapRenderer` — implement `render`, `cleanup`, `capabilities`. Register
  in `renderers/__init__.py::RENDERERS`. Pass via
  `Pipeline(cfg, renderer=...)` for ad-hoc use. `cleanup(marker)` MUST
  only delete maps carrying the marker (audit-safety contract).

## Testing strategy

| Layer | What | Where | Notes |
|---|---|---|---|
| Unit | Per-rule, per-source, per-factory, per-policy logic | `tests/unit/` | No Docker. Mock at adapter boundary (`MonitoringSource`, `MapRenderer`), never inside `topology/` / `layout/` / `render_policy/`. |
| Property | Layout invariants (no-overlap, children-within-parent) | `tests/unit/layout/` | Hypothesis-driven. |
| Round-trip | Generator factory → builder rule parity | `tests/unit/test_round_trip.py` | Catches drift between tag patterns factories write and the patterns rules expect. |
| Integration | Live Zabbix API contract | `tests/integration/` | Auto-managed Docker stack (Zabbix 7.x). |
| Visual | Rendered map DOM geometry | `tests/integration/test_visual.py` | Playwright (Chromium); screenshots saved to `tests/integration/screenshots/`. |

Every file in `topology/rules/` and `enrichment/sources/` MUST have a
matching test file. Coverage gate is 90% (`pytest --cov-fail-under=90`).

Use `FakeMonitoringSource` (`sources/_testing.py`) and the capturing
renderer in `renderers/_testing.py` for fast hermetic tests.

## No-suppressions hard rule

The following are **forbidden** anywhere in `src/`:

- `# type: ignore[...]`
- `# noqa[...]`
- `# pylint: disable=...`
- `# nosec`
- `# pragma: no cover`

If a tool complains, you fix the underlying issue or update the rule
globally in `pyproject.toml`. There is no "this one case is fine" — that's
how suppressions metastasize.

The only `[[tool.mypy.overrides]]` blocks are for stub-less third-party
libraries (`skopt`, `skimage`, `tifffile`); test code is held to the same
strict typing rules as `src/`.

When you hit a tool that seems wrong:

1. Re-read the warning — it's usually right.
2. If it's genuinely a false positive, update the global config so
   everyone benefits.
3. If you can't think how to satisfy the tool, ask before suppressing.

## QA gates

`scripts/qa` is the source of truth for "is this branch shippable?". It
runs, in order:

```
ruff check src tests
ruff format --check src tests
mypy src tests
pylint src/ tests/
bandit -r src/ -ll
vulture src/ vulture_whitelist.py --min-confidence 80
pip-audit                       # advisories don't block; reviewed manually
deptry src/
pytest -q --cov=zabbix_automap --cov-fail-under=90
```

All must pass before merging. `scripts/qa quick` runs the fast subset
(lint + mypy + unit tests) for inner-loop development.

`--cov-fail-under=90` means 90% line coverage across the whole package.
New code is expected to land with tests that keep coverage at or above the
gate.

## Conventional commits + commit-per-task pattern

Commit messages follow the `<type>: <short summary> (Task X.Y)` pattern.
Allowed types: `feat`, `fix`, `refactor`, `test`, `chore`, `docs`.

```
feat(topology): add localnet placement rule (Task 4.10)
refactor(config): migrate config.local.yaml to new AppConfig schema (Task 9.3)
docs: rewrite developer-guide + add contracts.md (Tasks 10.2, 10.7)
```

For multi-task batches the trailer block lists what landed and why. Bodies
focus on the **why**, not the **what** (the diff already shows the what).

One logical change per commit. If you're tempted to title a commit "and",
split it.
