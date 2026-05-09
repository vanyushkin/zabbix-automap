# Implementation Rules

Hard rules every contribution must follow. The architectural model and per-layer
authoring guides live in `docs/`; this is the one-page non-negotiables.
`CLAUDE.md` is the operational source of truth (commands, scripts, QA gates).

## Layer boundaries (strict)

The pipeline is `sources → enrichment → client_scope → topology → layout →
routing → render_policy → renderers`. Every boundary is a typed contract in
`src/zabbix_automap/contracts/`.

1. **`sources/`** — `MonitoringSource` adapter. Returns `list[RawHostFacts]`.
   No filtering, no grouping, no topology decisions.
2. **`enrichment/`** — Resolves semantic fields from chained `MetadataSource`
   plugins. Returns `list[EnrichedHost]` (with `ResolvedField` provenance).
   Knows nothing about topology or layout.
3. **`topology/`** — `TopologyEngine` runs registered `TopologyRule` plugins
   in priority order over the enriched-host list. Returns `TopologyTree`.
   Zero API calls; rules mutate via the `TopologyContext` DSL, never poke
   nodes directly.
4. **`layout/`** — `LayoutAlgorithm` populates `geometry` on every node.
   Returns `LayoutResult`. No Zabbix imports, no topology decisions.
5. **`routing/`** — `EdgeRouter` injects `NodeType.WAYPOINT` nodes into the
   tree to bend links and place link labels. Mutates `LayoutResult` in place.
6. **`render_policy/`** — Pure-data: matchers + templates → `RenderPlan`.
   No API calls.
7. **`renderers/`** — `MapRenderer` adapter translates `RenderPlan` to
   target-system API. No topology decisions. Idempotent via `automap_marker`.

Crossing these boundaries is a design error, not an implementation detail.

## Config access

- Only `config/` modules import pydantic or yaml.
- All other modules receive config as typed dataclass arguments — never read
  files directly.

## Naming

- Generated map names always carry `renderer.automap_name_prefix` (default
  `automap-`) so they don't collide with manually created maps.
- Generated test data is always identifiable by tag — generator factories
  stamp `automap.primitive=<type>` on every host they create.
- Cleanup operates exclusively on objects carrying the
  `automap_description_marker` (default `[automap-managed]`) — by design
  it never deletes anything it can't prove it created.

## Idempotency

- Every write to the monitoring system / renderer must check for the existing
  object first.
- Prefer update over create+delete to preserve the backend's internal IDs.
- Map cleanup must be safe to run on a partial dataset.

## Error handling

- Validate config fully at startup (pydantic). Fail fast before any API calls.
- Backend API errors are raised as-is — no silent swallowing.
- Generator cleanup must tolerate partially generated state.

## QA gates (non-negotiable)

`scripts/qa` is the source of truth for "is this branch shippable?". All gates
must pass before merge:

```bash
.venv/bin/ruff check src tests
.venv/bin/ruff format --check src tests
.venv/bin/mypy src tests
.venv/bin/pylint src tests              # 10/10 target
.venv/bin/bandit -ll -r src
.venv/bin/vulture src vulture_whitelist.py --min-confidence 80
.venv/bin/deptry src
.venv/bin/pip-audit                     # advisories don't block; reviewed manually
.venv/bin/pytest --cov-fail-under=90
```

Inner-loop verify is `scripts/qa quick` (lint + format + mypy + unit, ~10s).

**Suppressing a gate is forbidden.** `# type: ignore`, `# noqa`,
`# pylint: disable`, `# nosec`, and `# pragma: no cover` are not allowed in
`src/`. If a tool complains: fix the underlying issue, or update the rule
globally in `pyproject.toml`. Tests get a single relaxation (looser typing on
fixtures) declared in `[[tool.mypy.overrides]]`.

## Tests

- Write tests alongside the module, not after. Coverage gate is 90%
  (`pytest --cov-fail-under=90`).
- Unit tests live in `tests/unit/` and mirror the source tree.
- Mock at the **adapter boundary** (`MonitoringSource`, `MapRenderer`) using
  `FakeMonitoringSource` (`sources/_testing.py`) and the capturing renderer
  in `renderers/_testing.py` — never inside `topology/`, `layout/`,
  `routing/`, or `render_policy/`.
- Every file under `topology/rules/` and `enrichment/sources/` MUST have a
  matching test file.
- Layout invariants (no sibling overlap, children within parent, all nodes
  within canvas) are expressed as Hypothesis property tests in
  `tests/unit/layout/`.
- Round-trip tests (`tests/unit/test_round_trip.py`) verify generator
  factories and topology rules agree on the tag vocabulary they share.
- Integration tests live in `tests/integration/` and consume the auto-managed
  Zabbix Docker stack on port 8081 (see `tests/integration/README.md`).
- Visual integration tests use Playwright + Chromium; screenshots are
  written to `tests/integration/screenshots/`.

## Python style

- Python 3.11+ language features are allowed (`match`, `X | Y` unions,
  `Self`, etc.).
- All public functions and classes must have type annotations; mypy strict
  has zero exceptions in `src/`.
- Prefer `@dataclass(frozen=True)` for internal pipeline contracts; pydantic
  `BaseModel` for config and plugin params (validate at the boundary).
- No `print()` in library code — use `logging`, or `typer.echo` only in
  `main.py`.
