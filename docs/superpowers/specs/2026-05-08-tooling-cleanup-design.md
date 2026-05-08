# Tooling Cleanup — Design

**Date:** 2026-05-08
**Status:** Approved (brainstorming)

## Goal

Eliminate two recurring sources of confusion in the developer tooling:

1. **Stack ownership ambiguity.** Three independent components manage the
   Zabbix Docker stack — `scripts/stack-up.sh` (manual), `scripts/demo.sh`
   (its own teardown trap), and `tests/integration/conftest.py::zabbix_stack`
   (session fixture) — all targeting the same docker-compose project on the
   same port (8080). Mixing any two causes port-allocation conflicts and
   "who-stopped-it-this-time" debugging.

2. **Script proliferation with overlapping names.** 12 scripts in `scripts/`
   with several near-duplicates (`qa.sh` vs `check.sh`; thin
   `generate.sh`/`map.sh`/`cleanup.sh` wrappers over CLI; `test-unit.sh` /
   `test-integration.sh` / `test-visual.sh` as separate files). New
   contributors cannot tell at a glance which script does what.

The unifying outcome: physical separation of demo and test stacks (port
8080 vs 8081, distinct compose project names) eliminates the lifecycle
collision; a 4-entry-point script directory with subcommand structure makes
purpose obvious.

## Non-Goals

- **No new test types.** Existing pytest layout (`tests/unit/`,
  `tests/integration/`, visual via Playwright) stays intact.
- **No CI changes outside the script interface.** If `.github/workflows/`
  exists, only the script names it calls change; the test surface itself
  doesn't.
- **No CLI behavior changes.** The `zabbix-automap` Python entry point and
  its commands (`map`, `generate`, `metrics`) are unchanged. The thin
  `generate.sh`/`map.sh`/`cleanup.sh` wrappers are deleted because they
  add nothing over `.venv/bin/zabbix-automap <command>`; users invoke the
  CLI directly.
- **No new docker-compose semantics.** Two compose files instead of one,
  but each is a vanilla Zabbix stack on its own port + project name.

## Architecture Overview

### Two stacks, physically separated

```
┌────────────────────────────────────────────┐    ┌────────────────────────────────────────────┐
│ Demo stack                                 │    │ Tests stack                                │
│   port:        8080                        │    │   port:        8081                        │
│   project:     zabbix-automap-demo         │    │   project:     zabbix-automap-tests        │
│   compose:     docker-compose.demo.yml     │    │   compose:     docker-compose.test.yml     │
│   owner:       human                       │    │   owner:       pytest fixture              │
│   used by:     scripts/stack, scripts/demo │    │   used by:     scripts/test integration|   │
│                (Zabbix UI inspection)      │    │                          visual            │
└────────────────────────────────────────────┘    └────────────────────────────────────────────┘
```

The two stacks **never** collide: distinct ports, distinct compose project
names, distinct fixture targets. Both can run simultaneously.

### Test stack lifecycle (cooperative)

`tests/integration/conftest.py::zabbix_stack` becomes adaptive:

```
session start
   │
   ▼
healthy at http://localhost:8081/api_jsonrpc.php?
   │                                    │
   yes                                  no
   │                                    │
   ▼                                    ▼
 mark "external"               docker compose up -d
   │                              wait until ready
   │                              mark "owned"
   │                                    │
   └────────── tests run ───────────────┘
                   │
                   ▼
              external?  →  do NOT teardown (leave running)
                   │
                   no (owned by us)
                   │
                   ▼
              docker compose down -v
```

This means:

- **Local dev**: `scripts/stack up --tests` once → run `pytest` 100 times,
  each in <1s, stack persists between runs.
- **CI**: pytest fixture brings up + tears down → clean state per run.
- **Manual debugging**: after `scripts/test integration --keep-stack` (or
  on any failure with stack still up because fixture saw it as external),
  user can inspect 8081 in browser.

### Four-script directory layout

| Script | Subcommands | Touches Docker? | Writes files? |
|---|---|---|---|
| `scripts/qa` | default=`full`, `quick`, `fix` | no | only on `fix` |
| `scripts/test` | `unit`, `integration`, `visual` | only `integration`/`visual` | screenshots only |
| `scripts/stack` | `up`, `down`, `status`, `reset`; `--tests` flag | yes | no |
| `scripts/demo` | — | yes (demo stack) | no |

All scripts are POSIX bash, no extension, executable. `--help` on each prints
a concise usage block.

## Detailed Design

### A. `scripts/stack` — unified stack manager

**File**: `scripts/stack` (new). Replaces `scripts/stack-up.sh`,
`scripts/stack-down.sh`.

**Synopsis**:

```bash
scripts/stack up                    # demo stack on 8080
scripts/stack up --tests            # tests stack on 8081
scripts/stack down                  # demo stack
scripts/stack down --tests          # tests stack
scripts/stack status                # both stacks, formatted table
scripts/stack reset                 # demo: down + up (drops volumes)
scripts/stack reset --tests         # tests: down + up
```

**Behavior**:

- Internally branches on `--tests` to pick `docker-compose.test.yml` +
  project `zabbix-automap-tests` + URL `http://localhost:8081/api_jsonrpc.php`,
  or `docker-compose.demo.yml` + project `zabbix-automap-demo` + URL
  `http://localhost:8080/api_jsonrpc.php`.
- `up` is idempotent: if already healthy, prints "already up" and exits 0.
- `down` is idempotent: if already down, prints "already down" and exits 0.
- `status` prints both stacks regardless of `--tests`:
  ```
  demo  (8080):  up      uptime 1h23m
  tests (8081):  down
  ```
- Wait-until-ready loop polls the API endpoint with 300s timeout
  (extracted into a shared helper inside the script).

**Compose files**:

- `docker-compose.demo.yml` — new file, port 8080, project name encoded via
  the script's `-p zabbix-automap-demo` flag.
- `docker-compose.test.yml` — existing file, modified: port 8081, project
  pinned via `-p zabbix-automap-tests` flag (compose `name:` directive
  optional).
- Both files are byte-identical except for the `ports:` mapping on
  `zabbix-web`. Use a single source of truth via shared yaml fragment OR
  duplicate (4 lines diff) — implementation chooses the simpler.

### B. `scripts/test` — test runner with subcommands

**File**: `scripts/test` (new). Replaces `scripts/test-unit.sh`,
`scripts/test-integration.sh`, `scripts/test-visual.sh`.

**Synopsis**:

```bash
scripts/test unit [pytest_args...]
scripts/test integration [pytest_args...]   # needs tests stack on 8081
scripts/test visual [pytest_args...]        # needs tests stack on 8081, opens screenshots
```

**Behavior**:

- `unit` → `pytest tests/unit/` (no Docker).
- `integration` → ensures tests stack is up (calls `scripts/stack up
  --tests` if not), runs `pytest tests/integration/ --ignore=tests/integration/test_visual.py`.
  Does NOT tear down the stack at exit.
- `visual` → ensures tests stack is up, runs `pytest
  tests/integration/test_visual.py`, then `open` the latest screenshots
  directory under `tests/integration/screenshots/<timestamp>/` if it exists.
- All subcommands pass through extra args to pytest unchanged.
- `unit` is the dev inner-loop default; `integration` and `visual` are
  pre-merge / debugging-only.

**Pytest fixture changes** (see §C below): `zabbix_stack` is the actual
owner; `scripts/test` only ensures up-front the stack is healthy via
`scripts/stack up --tests` (idempotent). The fixture's reuse-vs-own
decision is unchanged from today's logic except for the new port.

### C. Pytest fixture cooperative lifecycle

**File**: `tests/integration/conftest.py` modifications.

**Constants change**:

```python
# Was:
ZABBIX_URL = os.getenv("ZABBIX_URL", "http://localhost:8080")
_COMPOSE_FILE = str(_PROJECT_ROOT / "docker-compose.test.yml")
# Add:
_COMPOSE_PROJECT = "zabbix-automap-tests"
ZABBIX_URL = os.getenv("ZABBIX_URL", "http://localhost:8081")
```

**Fixture body**:

```python
@pytest.fixture(scope="session")
def zabbix_stack() -> Generator[None, None, None]:
    if _is_healthy(f"{ZABBIX_URL}/api_jsonrpc.php"):
        yield  # external; do NOT tear down
        return
    subprocess.run(
        ["docker", "compose", "-p", _COMPOSE_PROJECT, "-f", _COMPOSE_FILE, "up", "-d"],
        check=True,
    )
    try:
        _wait_until_ready(f"{ZABBIX_URL}/api_jsonrpc.php", _READY_TIMEOUT)
        yield
    finally:
        subprocess.run(
            ["docker", "compose", "-p", _COMPOSE_PROJECT, "-f", _COMPOSE_FILE, "down", "-v"],
            check=True,
        )
```

`_is_healthy()` is a thin wrapper around `_wait_until_ready` with a 1-second
deadline.

The same `-p _COMPOSE_PROJECT` is passed to every `docker compose`
invocation in the codebase (script + fixture) so they all reference the
same project namespace.

### D. `scripts/qa` — code quality with subcommands

**File**: `scripts/qa` (new). Replaces `scripts/qa.sh`, `scripts/check.sh`,
`scripts/fix.sh`.

**Synopsis**:

```bash
scripts/qa            # full gate (default)
scripts/qa quick      # fast inner-loop subset
scripts/qa fix        # auto-fix lint + format (writes files)
```

**Behavior**:

- `full` (default, no arg): runs the existing `qa.sh` body verbatim
  (compileall + ruff check + ruff format-check + mypy + pylint + bandit +
  vulture + pip-audit + deptry + pytest with `--cov-fail-under=90` +
  visual smoke). No Docker, no integration tests.
- `quick`: runs `ruff check + ruff format --check + mypy + pytest tests/unit/`.
  No pylint, no bandit, no vulture, no coverage gate, no visual smoke.
  Target wall time ≤ 10s on a developer laptop.
- `fix`: runs `ruff check --fix + ruff format`. Writes files in place.
  No tests, no other gates.

**Help output**:

```
Usage:
  scripts/qa [quick|fix]

Subcommands:
  full (default)  full shippable gate (lint, type, security, coverage)
  quick           fast inner-loop verify (lint, type, unit tests)
  fix             auto-fix lint + format (writes files in place)
```

### E. `scripts/demo` — end-to-end self-contained demo

**File**: `scripts/demo` (renamed from `scripts/demo.sh`). Behavior largely
unchanged except for stack management.

**Changes from current `demo.sh`**:

- Uses `scripts/stack up` (demo stack on 8080), not its own
  `docker compose up`. The `stack` script's idempotency means re-running
  `demo` doesn't try to bring up a second instance.
- On exit (trap EXIT/INT/TERM), runs `scripts/stack down` only if `demo`
  brought it up itself (tracks `STACK_OWNED` flag). If user ran
  `scripts/stack up` beforehand for inspection, `demo` leaves it running.
- Optional `--keep-stack` flag forces `demo` to leave the stack running on
  exit even if it owned the lifecycle.

The metric-loop background process management stays as-is.

### F. CLI wrappers — deleted

`scripts/generate.sh`, `scripts/map.sh`, `scripts/cleanup.sh` are deleted.
Each is a 22-line wrapper around `.venv/bin/zabbix-automap <command>
--config <path>` and adds nothing over the CLI. CLAUDE.md's
"Project Commands (raw)" section already documents the CLI invocations;
that documentation becomes the recommended path.

### G. Test-stack URL env var

`tests/integration/conftest.py` reads `ZABBIX_URL` (existing env var) with
the default flipped from `http://localhost:8080` to `http://localhost:8081`.
Manual override via `ZABBIX_URL` still works (CI, custom port testing).
No new env var introduced — keeping the surface minimal.

## Migration / Breaking Changes

This is a coherent breaking change to the script interface. CI and any
external automation that calls `scripts/<name>.sh` must update.

| Old | New |
|---|---|
| `scripts/qa.sh` | `scripts/qa` |
| `scripts/check.sh` | `scripts/qa quick` |
| `scripts/fix.sh` | `scripts/qa fix` |
| `scripts/test-unit.sh` | `scripts/test unit` |
| `scripts/test-integration.sh` | `scripts/test integration` |
| `scripts/test-visual.sh` | `scripts/test visual` |
| `scripts/stack-up.sh` | `scripts/stack up` |
| `scripts/stack-down.sh` | `scripts/stack down` |
| `scripts/generate.sh` | `.venv/bin/zabbix-automap generate --config <path>` |
| `scripts/map.sh` | `.venv/bin/zabbix-automap map --config <path>` |
| `scripts/cleanup.sh` | `.venv/bin/zabbix-automap generate --config <path> --cleanup --yes` |
| `scripts/demo.sh` | `scripts/demo` |

The Zabbix UI for tests moves from `localhost:8080` to `localhost:8081`.
`ZABBIX_URL` env var continues to work for manual overrides.

No backwards-compatibility symlinks. Anyone with stale references to
`scripts/qa.sh` will see "command not found" — clear failure mode.

## Documentation Updates

- **`CLAUDE.md` "Scripts" section**: rebuild the table from 12 entries to
  4 (qa, test, stack, demo) with subcommand documentation. New sub-section
  "Demo vs test stacks" explaining 8080 / 8081 separation and the
  cooperative fixture lifecycle.
- **`CLAUDE.md` "Project Commands (raw)" section**: replace any
  `scripts/*.sh` references with the new entry points. The list MUST be
  agent-friendly — when an AI agent reads `CLAUDE.md` to figure out how to
  verify the project, the four commands below should be immediately
  greppable (one block, no buried prose):

  ```
  scripts/qa quick           # fast inner-loop verify (~10s, no Docker)
  scripts/qa                 # full shippable gate (~30s, no Docker)
  scripts/qa fix             # auto-fix lint + format (writes files)
  scripts/test unit          # unit tests only (no Docker)
  scripts/test integration   # integration tests (auto-manages tests stack on 8081)
  scripts/test visual        # visual playwright tests (8081, opens screenshots)
  scripts/stack up           # demo stack on 8080 (for human inspection)
  scripts/stack up --tests   # tests stack on 8081 (for fast pytest reruns)
  scripts/stack status       # show both stacks at once
  scripts/demo               # end-to-end self-contained demo (8080)
  ```

  Stating these commands in CLAUDE.md verbatim lets the agent paste them
  directly into Bash without having to grep across multiple sections.
- **`README.md`**: replace any script references; document `scripts/demo`
  as the recommended "see the project work" command and `scripts/qa` as
  the contributor-facing gate.
- **`docs/developer-guide.md`**: update inner-loop guidance to use
  `scripts/qa quick`. Update integration-test guidance to call
  `scripts/test integration` and explain the 8081 reuse model.

## Testing Strategy

- **Bash scripts have no unit tests** (project convention; same as today).
- **Manual smoke**:
  - `scripts/qa quick` — ≤10s, lint+type+unit pass.
  - `scripts/qa` — full gate, same output as before.
  - `scripts/qa fix` — runs ruff fix on a deliberately-broken file, file
    is reformatted.
  - `scripts/stack up`, `down`, `status` round-trip with idempotency check
    (running `up` twice produces the second-run "already up" path).
  - `scripts/stack up --tests` followed by `scripts/test integration` — no
    teardown after pytest finishes.
  - `scripts/test integration` from cold (no stack) — fixture brings up
    8081, runs, tears down.
  - `scripts/demo` — full flow on 8080, teardown on Ctrl+C.
  - `scripts/stack up` (demo, 8080) **and** `scripts/test integration`
    (tests, 8081) running simultaneously — both succeed, neither is
    affected by the other.
- **Documentation review**: skim CLAUDE.md to ensure no stale `*.sh`
  references remain.

## Phase Order (for implementation plan)

1. **Compose**: rename existing `docker-compose.test.yml` to bind 8081 and
   carry the new project marker (or invoke via `-p`). Add
   `docker-compose.demo.yml` for 8080 (port-only delta from test).
2. **Pytest fixture**: update `tests/integration/conftest.py` for 8081 +
   reuse-vs-own logic + new env var.
3. **Stack script**: write `scripts/stack` with subcommands.
4. **Test script**: write `scripts/test` with subcommands; ensure it calls
   `scripts/stack up --tests` for `integration` / `visual` subcommands.
5. **QA script**: write `scripts/qa` with subcommands (`full`/`quick`/`fix`).
6. **Demo script**: rename `scripts/demo.sh` to `scripts/demo`; switch its
   stack management to `scripts/stack up/down`.
7. **Delete obsolete scripts**: 11 files (qa.sh, check.sh, fix.sh,
   stack-up.sh, stack-down.sh, test-unit.sh, test-integration.sh,
   test-visual.sh, generate.sh, map.sh, cleanup.sh).
8. **Documentation**: update CLAUDE.md scripts table, scripts/demo references,
   developer-guide.md inner-loop guidance, README if any script references.
9. **Final manual smoke**: run the full smoke checklist above.

## Definition of Done

- 4 scripts in `scripts/`: `qa`, `test`, `stack`, `demo` (no `.sh` suffix).
- 11 old scripts removed.
- Zero references to deleted script names in `CLAUDE.md`, `README.md`,
  `docs/`, or anywhere in `tests/` and `src/`.
- `scripts/qa` (full) passes on the current branch.
- `scripts/test integration` passes against test stack on 8081.
- `scripts/stack up` (8080) and `scripts/test integration` (8081) running
  in parallel — neither breaks.
- `scripts/demo` works end-to-end on 8080 without affecting the test
  stack.
- `ZABBIX_URL` env var default points at 8081; manual override still works.
- CLAUDE.md "Scripts" section reflects the new 4-entry-point table and
  documents the 8080 vs 8081 ownership split.
- CLAUDE.md "Project Commands (raw)" block contains all 10 canonical
  invocations (qa quick/full/fix; test unit/integration/visual; stack
  up/status; stack up --tests; demo) as a single greppable code block —
  agents can paste them directly without prose-spelunking.

## Out of Scope (Future Work)

- Migrate to a single `scripts/dev <subcommand>` super-entry point.
- Replace bash with Python click/typer for nicer help output.
- Add `scripts/lint` as a separate alias for `scripts/qa quick` if
  developer feedback wants the shorter name.
- Pre-commit hook integration (could call `scripts/qa quick` or
  `scripts/qa fix`).
