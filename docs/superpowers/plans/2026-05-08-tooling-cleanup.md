# Tooling Cleanup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the 12-script `scripts/` directory with 4 subcommand-driven entry points (`qa`, `test`, `stack`, `demo`); separate the Zabbix demo and tests stacks onto distinct ports (8080 vs 8081) and compose project names so they never collide.

**Architecture:** Two physical Docker stacks, each owned by a single component — demo stack (8080, project `zabbix-automap-demo`) by humans via `scripts/stack`, tests stack (8081, project `zabbix-automap-tests`) by `tests/integration/conftest.py::zabbix_stack` fixture. Fixture is cooperative: reuses an externally-running healthy 8081 stack without tearing it down at session end; brings up + tears down only when it created the stack.

**Tech Stack:** POSIX bash, docker-compose, pytest fixture, existing `zabbix-automap` Python CLI (no source-level changes).

**Spec:** `docs/superpowers/specs/2026-05-08-tooling-cleanup-design.md`

---

## File Structure

| File | Status | Responsibility |
|---|---|---|
| `docker-compose.demo.yml` | create | Zabbix stack on port 8080 (used by `scripts/demo` and `scripts/stack up`) |
| `docker-compose.test.yml` | modify | Zabbix stack on port 8081 (used by pytest fixture and `scripts/stack up --tests`) |
| `tests/integration/conftest.py` | modify | URL default → 8081; add reuse-vs-own logic for `zabbix_stack` fixture; pin compose `-p zabbix-automap-tests` |
| `scripts/stack` | create | unified stack manager: `up\|down\|status\|reset` with `--tests` flag |
| `scripts/qa` | create | code-quality runner: default `full`; subcommands `quick`, `fix` |
| `scripts/test` | create | test runner: subcommands `unit`, `integration`, `visual` (latter two manage 8081 stack via `scripts/stack`) |
| `scripts/demo` | create (replaces `demo.sh`) | end-to-end demo on 8080; delegates stack lifecycle to `scripts/stack` |
| `scripts/qa.sh` | delete | replaced by `scripts/qa` |
| `scripts/check.sh` | delete | replaced by `scripts/qa quick` |
| `scripts/fix.sh` | delete | replaced by `scripts/qa fix` |
| `scripts/test-unit.sh` | delete | replaced by `scripts/test unit` |
| `scripts/test-integration.sh` | delete | replaced by `scripts/test integration` |
| `scripts/test-visual.sh` | delete | replaced by `scripts/test visual` |
| `scripts/stack-up.sh` | delete | replaced by `scripts/stack up` |
| `scripts/stack-down.sh` | delete | replaced by `scripts/stack down` |
| `scripts/generate.sh` | delete | use `.venv/bin/zabbix-automap generate --config <path>` directly |
| `scripts/map.sh` | delete | use `.venv/bin/zabbix-automap map --config <path>` directly |
| `scripts/cleanup.sh` | delete | use `.venv/bin/zabbix-automap generate --config <path> --cleanup --yes` |
| `scripts/demo.sh` | delete | renamed to `scripts/demo` |
| `CLAUDE.md` | modify | Scripts section rewritten; Project Commands (raw) block updated; new Demo-vs-tests-stacks section |
| `README.md` | modify | replace any `scripts/*.sh` references |
| `docs/architecture.md` | modify | replace `scripts/qa.sh` references |
| `docs/developer-guide.md` | modify | replace inner-loop guidance (`check.sh` → `qa quick`); update integration-test guidance |
| `docs/user-guide.md` | modify | replace `scripts/demo.sh` references |

---

## Phase A — Infrastructure (compose files + pytest fixture)

### Task A.1: Add `docker-compose.demo.yml` for the 8080 demo stack

**Files:**
- Create: `docker-compose.demo.yml`

The new file is byte-identical to `docker-compose.test.yml` (existing,
still on 8080 — Task A.2 will move it to 8081). Demo and tests will
diverge on port number and compose project name only. Project name is
NOT encoded inside the YAML (we use the `docker compose -p <name>` CLI
flag from each consumer instead, to keep both YAML files port-only-different
and keep the existing fixture import path unchanged).

- [ ] **Step 1: Copy the existing test compose file as the demo template**

```bash
cp docker-compose.test.yml docker-compose.demo.yml
```

- [ ] **Step 2: Verify the copy parses and starts (smoke test)**

Run:

```bash
docker compose -f docker-compose.demo.yml -p zabbix-automap-demo config > /dev/null
echo "demo compose syntax OK"
```

Expected: prints `demo compose syntax OK` (no validation errors).

- [ ] **Step 3: Commit**

```bash
git add docker-compose.demo.yml
git commit -m "infra(compose): add docker-compose.demo.yml for the demo stack (8080)"
```

### Task A.2: Move `docker-compose.test.yml` to port 8081

**Files:**
- Modify: `docker-compose.test.yml`

The only change is the port mapping on the `zabbix-web` service.
Healthcheck inside the container still uses 8080 (container's own port),
which is unchanged.

- [ ] **Step 1: Update the port mapping**

In `docker-compose.test.yml`, locate the `zabbix-web` service block and
change its `ports:` entry from:

```yaml
    ports:
      - "8080:8080"
```

to:

```yaml
    ports:
      - "8081:8080"
```

The internal port stays 8080 (so the existing in-container healthcheck
URL `http://localhost:8080/api_jsonrpc.php` is unchanged); only the
host-side port differs.

- [ ] **Step 2: Verify the file still parses**

```bash
docker compose -f docker-compose.test.yml -p zabbix-automap-tests config > /dev/null
echo "test compose syntax OK"
```

Expected: prints `test compose syntax OK`.

- [ ] **Step 3: Commit**

```bash
git add docker-compose.test.yml
git commit -m "infra(compose): move tests stack to port 8081 (frees 8080 for demo)"
```

### Task A.3: Pytest fixture — switch to 8081 with `-p zabbix-automap-tests`

**Files:**
- Modify: `tests/integration/conftest.py`

Two surface changes: the default URL flips from 8080 → 8081, and every
`docker compose` invocation gains `-p zabbix-automap-tests`. Lifecycle
logic (always-up + always-down) stays as today; reuse logic comes in
Task A.4 in a separate commit so the change is bisectable.

- [ ] **Step 1: Update constants and project marker**

In `tests/integration/conftest.py`, find the constants block near the top:

```python
ZABBIX_URL = os.getenv("ZABBIX_URL", "http://localhost:8080")
```

Replace with:

```python
ZABBIX_URL = os.getenv("ZABBIX_URL", "http://localhost:8081")
```

Then find `_COMPOSE_FILE = ...` and immediately below add:

```python
_COMPOSE_PROJECT = "zabbix-automap-tests"
```

- [ ] **Step 2: Pin the compose project on every `docker compose` invocation**

In the same file, find the existing `zabbix_stack` fixture body. Both
`subprocess.run([...])` calls must add `-p _COMPOSE_PROJECT` between
`compose` and `-f`. Replace the existing call shape:

```python
    subprocess.run(["docker", "compose", "-f", _COMPOSE_FILE, "up", "-d"], check=True)
    try:
        _wait_until_ready(f"{ZABBIX_URL}/api_jsonrpc.php", _READY_TIMEOUT)
        yield
    finally:
        subprocess.run(["docker", "compose", "-f", _COMPOSE_FILE, "down", "-v"], check=True)
```

with:

```python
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

- [ ] **Step 3: Run the unit suite to confirm no regression**

Run:

```bash
.venv/bin/pytest tests/unit/ -q
```

Expected: PASS (the conftest change does not affect unit tests, but this
verifies you didn't break imports).

- [ ] **Step 4: Run integration tests against the new port** *(requires Docker)*

Run:

```bash
.venv/bin/pytest tests/integration/test_pipeline.py -q
```

Expected: PASS — the fixture brings up the stack on 8081, runs the test,
tears down. No port conflict with anything on 8080.

- [ ] **Step 5: Commit**

```bash
git add tests/integration/conftest.py
git commit -m "test(conftest): point tests stack at 8081, project zabbix-automap-tests"
```

### Task A.4: Pytest fixture — cooperative reuse-vs-own lifecycle

**Files:**
- Modify: `tests/integration/conftest.py`

When 8081 is already healthy at fixture setup, reuse it and skip
teardown at session end. Otherwise behave as today (bring up, wait, tear
down). The decision is a one-second healthcheck at fixture entry.

- [ ] **Step 1: Add the healthcheck helper**

In `tests/integration/conftest.py`, immediately AFTER the existing
`_wait_until_ready` function definition, add:

```python
def _is_healthy(url: str, timeout_s: float = 1.0) -> bool:
    """One-shot health probe (no retries). Returns True iff Zabbix API responds."""
    payload = json.dumps({"jsonrpc": "2.0", "method": "apiinfo.version", "id": 1, "params": {}})
    data = payload.encode()
    try:
        req = urllib.request.Request(
            url, data=data, headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            body: object = json.loads(resp.read())
            return isinstance(body, dict) and "result" in body
    except (OSError, json.JSONDecodeError, ValueError):
        return False
```

- [ ] **Step 2: Replace `zabbix_stack` body with cooperative lifecycle**

Replace the `zabbix_stack` fixture body (the body, not the signature
or decorator) with:

```python
def zabbix_stack() -> Generator[None, None, None]:
    """Bring up the Zabbix tests stack for the session, with cooperative reuse.

    If 8081 is already healthy at fixture entry (e.g. developer ran
    ``scripts/stack up --tests`` for fast pytest reruns), reuse it and
    leave it running at session end. Otherwise we own the lifecycle:
    bring it up, wait for ready, tear it down at session end.
    """
    health_url = f"{ZABBIX_URL}/api_jsonrpc.php"
    if _is_healthy(health_url):
        yield
        return

    subprocess.run(
        ["docker", "compose", "-p", _COMPOSE_PROJECT, "-f", _COMPOSE_FILE, "up", "-d"],
        check=True,
    )
    try:
        _wait_until_ready(health_url, _READY_TIMEOUT)
        yield
    finally:
        subprocess.run(
            ["docker", "compose", "-p", _COMPOSE_PROJECT, "-f", _COMPOSE_FILE, "down", "-v"],
            check=True,
        )
```

- [ ] **Step 3: Verify integration tests with cold stack** *(requires Docker)*

Make sure no test stack is running, then:

```bash
docker compose -p zabbix-automap-tests -f docker-compose.test.yml down -v 2>/dev/null || true
.venv/bin/pytest tests/integration/test_pipeline.py -q
```

Expected: fixture brings up the stack, runs, tears down. PASS.

- [ ] **Step 4: Verify integration tests reuse a hot stack** *(requires Docker)*

Bring up the test stack manually first, run pytest, then verify the
stack is STILL running afterward:

```bash
docker compose -p zabbix-automap-tests -f docker-compose.test.yml up -d
# wait for health
until curl -sf -X POST -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","method":"apiinfo.version","id":1,"params":{}}' \
  http://localhost:8081/api_jsonrpc.php | grep -q '"result"'; do sleep 2; done
.venv/bin/pytest tests/integration/test_pipeline.py -q
docker ps --filter 'name=zabbix-automap-tests' --format '{{.Names}}: {{.Status}}'
```

Expected: pytest passes; the second `docker ps` line still shows the
stack running (was reused, not torn down).

- [ ] **Step 5: Tear down the manually-started stack**

```bash
docker compose -p zabbix-automap-tests -f docker-compose.test.yml down -v
```

- [ ] **Step 6: Commit**

```bash
git add tests/integration/conftest.py
git commit -m "test(conftest): cooperative zabbix_stack — reuse a hot 8081 stack, no teardown"
```

---

## Phase B — New scripts

### Task B.1: Create `scripts/stack`

**Files:**
- Create: `scripts/stack` (executable)

Subcommands: `up`, `down`, `status`, `reset`. Flag `--tests` selects the
tests stack (8081, project `zabbix-automap-tests`,
`docker-compose.test.yml`); without it, demo (8080,
`zabbix-automap-demo`, `docker-compose.demo.yml`).

- [ ] **Step 1: Create the script body**

Create `scripts/stack` with this content:

```bash
#!/usr/bin/env bash
# Manage the local Zabbix Docker stacks.
#
# Two physical stacks (never collide):
#   demo   port 8080  project zabbix-automap-demo   docker-compose.demo.yml
#   tests  port 8081  project zabbix-automap-tests  docker-compose.test.yml
#
# Usage:
#   scripts/stack up                  # demo stack
#   scripts/stack up --tests          # tests stack
#   scripts/stack down [--tests]
#   scripts/stack status              # both stacks
#   scripts/stack reset [--tests]     # down + up (drops volumes)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if ! command -v docker &> /dev/null; then
    echo "ERROR: docker not found. Install Docker Desktop." >&2
    exit 1
fi

# ── Subcommand parsing ────────────────────────────────────────────────────────
SUBCMD="${1:-}"
case "$SUBCMD" in
    up|down|status|reset) shift ;;
    -h|--help|"") cat <<USAGE
scripts/stack — manage demo (8080) and tests (8081) Zabbix Docker stacks

Subcommands:
  up         bring up the stack (idempotent — exit 0 if already healthy)
  down       stop and remove the stack (drops volumes)
  status     show both stacks regardless of --tests
  reset      down + up (forces a clean rebuild)

Flags:
  --tests    operate on the tests stack (8081) instead of demo (8080)
USAGE
        exit 0 ;;
    *) echo "ERROR: unknown subcommand: $SUBCMD" >&2; exit 1 ;;
esac

USE_TESTS=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --tests) USE_TESTS=1; shift ;;
        *) echo "ERROR: unknown flag: $1" >&2; exit 1 ;;
    esac
done

if [ "$USE_TESTS" -eq 1 ]; then
    PROJECT="zabbix-automap-tests"
    COMPOSE="docker-compose.test.yml"
    PORT=8081
    LABEL="tests"
else
    PROJECT="zabbix-automap-demo"
    COMPOSE="docker-compose.demo.yml"
    PORT=8080
    LABEL="demo"
fi

API_URL="http://localhost:${PORT}/api_jsonrpc.php"

# ── Helpers ───────────────────────────────────────────────────────────────────
_is_healthy() {
    curl -sf -X POST -H 'Content-Type: application/json' \
        -d '{"jsonrpc":"2.0","method":"apiinfo.version","id":1,"params":{}}' \
        "$API_URL" 2>/dev/null | grep -q '"result"'
}

_wait_until_ready() {
    local deadline=$((SECONDS + 300))
    while [ $SECONDS -lt $deadline ]; do
        if _is_healthy; then return 0; fi
        printf "."
        sleep 2
    done
    echo ""
    echo "ERROR: ${LABEL} stack did not become ready within 300s." >&2
    return 1
}

_compose() {
    docker compose -p "$PROJECT" -f "$COMPOSE" "$@"
}

# ── Subcommand bodies ─────────────────────────────────────────────────────────
do_up() {
    if _is_healthy; then
        echo "${LABEL} stack already up (port ${PORT})."
        return 0
    fi
    echo "==> Starting ${LABEL} stack..."
    _compose up -d
    echo -n "==> Waiting for ${LABEL} API at ${API_URL} "
    _wait_until_ready
    echo ""
    echo "==> ${LABEL} ready at http://localhost:${PORT}  (Admin / zabbix)"
}

do_down() {
    if ! docker ps --filter "name=^${PROJECT}-" --format '{{.Names}}' | grep -q .; then
        echo "${LABEL} stack already down."
        return 0
    fi
    echo "==> Stopping ${LABEL} stack..."
    _compose down -v
    echo "==> ${LABEL} stack stopped."
}

do_status() {
    for tuple in "demo:zabbix-automap-demo:8080" "tests:zabbix-automap-tests:8081"; do
        IFS=":" read -r tlabel tproject tport <<< "$tuple"
        if curl -sf -X POST -H 'Content-Type: application/json' \
            -d '{"jsonrpc":"2.0","method":"apiinfo.version","id":1,"params":{}}' \
            "http://localhost:${tport}/api_jsonrpc.php" 2>/dev/null | grep -q '"result"'; then
            printf "%-6s (%d): up\n" "$tlabel" "$tport"
        else
            printf "%-6s (%d): down\n" "$tlabel" "$tport"
        fi
    done
}

do_reset() {
    do_down
    do_up
}

case "$SUBCMD" in
    up) do_up ;;
    down) do_down ;;
    status) do_status ;;
    reset) do_reset ;;
esac
```

- [ ] **Step 2: Make it executable**

```bash
chmod +x scripts/stack
```

- [ ] **Step 3: Verify `--help` works**

```bash
scripts/stack --help
```

Expected: prints the usage block above, exits 0.

- [ ] **Step 4: Verify `status` works without Docker action**

```bash
scripts/stack status
```

Expected: prints two lines like `demo  (8080): down` / `tests (8081): down`
(or `up` if anything is currently running). No errors.

- [ ] **Step 5: Smoke-test up + down round-trip on the demo stack** *(requires Docker)*

```bash
scripts/stack up
curl -sf -X POST -H 'Content-Type: application/json' \
    -d '{"jsonrpc":"2.0","method":"apiinfo.version","id":1,"params":{}}' \
    http://localhost:8080/api_jsonrpc.php | grep -q '"result"' && echo "demo OK"
scripts/stack up   # idempotency check
scripts/stack down
scripts/stack down # idempotency check
```

Expected: first `up` brings it up, prints `demo ready ...`. The
verification grep prints `demo OK`. The second `up` prints `demo stack
already up (port 8080).` and exits 0. First `down` shuts it. Second
`down` prints `demo stack already down.` and exits 0.

- [ ] **Step 6: Commit**

```bash
git add scripts/stack
git commit -m "feat(scripts): unified stack manager with --tests flag (replaces stack-up/down.sh)"
```

### Task B.2: Create `scripts/qa`

**Files:**
- Create: `scripts/qa` (executable)

Subcommands:
- (none, default = `full`) — runs the full shippable gate (existing
  `qa.sh` body verbatim).
- `quick` — runs the fast inner-loop subset (lint + format-check + mypy
  + unit pytest). No Docker.
- `fix` — runs `ruff check --fix` + `ruff format` (writes files).

- [ ] **Step 1: Create the script**

Create `scripts/qa` with this content:

```bash
#!/usr/bin/env bash
# Code-quality runner.
#
# Usage:
#   scripts/qa            # full shippable gate (default)
#   scripts/qa quick      # fast inner-loop verify (lint + type + unit tests)
#   scripts/qa fix        # auto-fix lint + format (writes files in place)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -d ".venv" ]; then
    echo "ERROR: .venv not found. Run: python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'" >&2
    exit 1
fi

SUBCMD="${1:-full}"
case "$SUBCMD" in
    -h|--help)
        cat <<USAGE
scripts/qa — code-quality runner

Subcommands:
  full (default)  full shippable gate (lint + type + pylint + bandit + vulture + coverage + visual smoke)
  quick           fast inner-loop verify (~10s, no Docker)
  fix             auto-fix lint + format (writes files in place)
USAGE
        exit 0 ;;
    full|quick|fix) ;;
    *) echo "ERROR: unknown subcommand: $SUBCMD" >&2; exit 1 ;;
esac

if [ "$SUBCMD" = "fix" ]; then
    echo "==> ruff check --fix"
    .venv/bin/ruff check --fix src tests
    echo
    echo "==> ruff format"
    .venv/bin/ruff format src tests
    echo
    echo "==> ALL FIXES APPLIED"
    exit 0
fi

if [ "$SUBCMD" = "quick" ]; then
    echo "==> ruff check"
    .venv/bin/ruff check src tests
    echo
    echo "==> ruff format --check"
    .venv/bin/ruff format --check src tests
    echo
    echo "==> mypy"
    .venv/bin/mypy src tests
    echo
    echo "==> pytest unit"
    .venv/bin/pytest tests/unit/ -q
    echo
    echo "==> QUICK CHECKS PASSED"
    exit 0
fi

# full
echo "==> compileall"
.venv/bin/python -m compileall -q src tests

echo
echo "==> ruff check"
.venv/bin/ruff check src tests

echo
echo "==> ruff format --check"
.venv/bin/ruff format --check src tests

echo
echo "==> mypy"
.venv/bin/mypy src tests

echo
echo "==> pylint"
.venv/bin/pylint src/ tests/

echo
echo "==> bandit"
.venv/bin/bandit -r src/ -ll

echo
echo "==> vulture"
.venv/bin/vulture src/ vulture_whitelist.py --min-confidence 80

echo
echo "==> pip-audit"
.venv/bin/pip-audit || echo "(advisories don't block; review manually)"

echo
echo "==> deptry"
.venv/bin/deptry src/

echo
echo "==> pytest with coverage"
# Visual tests are intentionally excluded from the QA gate — they run in
# scripts/test visual against the tests stack (8081). The unit + non-visual
# integration suite hits >= 90% coverage on its own.
.venv/bin/pytest -q \
    --ignore=tests/integration/test_visual.py \
    --cov=zabbix_automap --cov-report=term-missing --cov-fail-under=90

echo
echo "==> visual smoke (1 case)"
.venv/bin/pytest tests/integration/test_visual_smoke.py -q

echo
echo "==> ALL QA GATES PASSED"
```

- [ ] **Step 2: Make it executable**

```bash
chmod +x scripts/qa
```

- [ ] **Step 3: Verify `--help` works**

```bash
scripts/qa --help
```

Expected: usage block, exit 0.

- [ ] **Step 4: Smoke-test `quick`**

```bash
scripts/qa quick
```

Expected: prints `QUICK CHECKS PASSED` (or fails on real lint/type
errors — fix them before proceeding).

- [ ] **Step 5: Smoke-test `full`**

```bash
scripts/qa
```

Expected: prints `ALL QA GATES PASSED`.

- [ ] **Step 6: Smoke-test `fix` does not regress already-clean code**

```bash
scripts/qa fix
git status --short
```

Expected: prints `ALL FIXES APPLIED`. `git status --short` shows no
modified files (already formatted).

- [ ] **Step 7: Commit**

```bash
git add scripts/qa
git commit -m "feat(scripts): unified qa runner with quick/fix subcommands (replaces qa.sh, check.sh, fix.sh)"
```

### Task B.3: Create `scripts/test`

**Files:**
- Create: `scripts/test` (executable)

Subcommands `unit`, `integration`, `visual`. The latter two delegate
stack management to `scripts/stack up --tests` (idempotent — fast no-op
if already running).

- [ ] **Step 1: Create the script**

Create `scripts/test` with this content:

```bash
#!/usr/bin/env bash
# Test runner.
#
# Usage:
#   scripts/test unit [pytest_args...]           # unit tests (no Docker)
#   scripts/test integration [pytest_args...]    # integration tests (tests stack on 8081)
#   scripts/test visual [pytest_args...]         # visual tests (tests stack, opens screenshots)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -d ".venv" ]; then
    echo "ERROR: .venv not found. Run: python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'" >&2
    exit 1
fi

SUBCMD="${1:-}"
case "$SUBCMD" in
    -h|--help|"")
        cat <<USAGE
scripts/test — test runner

Subcommands:
  unit          fast unit tests (no Docker)
  integration   integration tests against the tests stack on 8081
  visual        visual playwright tests; opens latest screenshots after
USAGE
        exit 0 ;;
    unit|integration|visual) shift ;;
    *) echo "ERROR: unknown subcommand: $SUBCMD" >&2; exit 1 ;;
esac

if [ "$SUBCMD" != "unit" ] && ! command -v docker &> /dev/null; then
    echo "ERROR: docker not found. Install Docker Desktop to run ${SUBCMD} tests." >&2
    exit 1
fi

case "$SUBCMD" in
    unit)
        echo "==> pytest tests/unit/"
        .venv/bin/pytest tests/unit/ -v "$@"
        ;;
    integration)
        echo "==> Ensuring tests stack is up..."
        "$ROOT/scripts/stack" up --tests
        echo "==> pytest tests/integration/ (excluding visual)"
        .venv/bin/pytest tests/integration/ \
            --ignore=tests/integration/test_visual.py \
            -v "$@"
        ;;
    visual)
        echo "==> Ensuring tests stack is up..."
        "$ROOT/scripts/stack" up --tests
        echo "==> pytest tests/integration/test_visual.py"
        .venv/bin/pytest tests/integration/test_visual.py -v "$@"
        SCREENSHOTS_BASE="tests/integration/screenshots"
        LATEST_DIR="$(ls -td "$SCREENSHOTS_BASE"/[0-9]* 2>/dev/null | head -1 || true)"
        if [ -n "$LATEST_DIR" ] && ls "$LATEST_DIR"/*.png 2>/dev/null | head -1 > /dev/null; then
            echo ""
            echo "==> Opening screenshots from $LATEST_DIR/"
            open "$LATEST_DIR"/*.png 2>/dev/null || true
        fi
        ;;
esac
```

- [ ] **Step 2: Make it executable**

```bash
chmod +x scripts/test
```

- [ ] **Step 3: Verify `--help` works**

```bash
scripts/test --help
```

Expected: usage block, exit 0.

- [ ] **Step 4: Smoke-test `unit`**

```bash
scripts/test unit -q
```

Expected: pytest runs unit suite. PASS.

- [ ] **Step 5: Smoke-test `integration`** *(requires Docker)*

```bash
scripts/stack down --tests 2>/dev/null || true   # cold start
scripts/test integration tests/integration/test_pipeline.py
```

Expected: `scripts/stack up --tests` brings up 8081, pytest runs and
passes. After the run, `scripts/stack status` should still show
`tests (8081): up` because the fixture saw the stack as healthy at
fixture entry (it had just been brought up by the stack subcommand,
not by the fixture). Verify:

```bash
scripts/stack status
scripts/stack down --tests
```

Expected: `tests (8081): up`, then second command tears it down.

- [ ] **Step 6: Commit**

```bash
git add scripts/test
git commit -m "feat(scripts): unified test runner with unit/integration/visual subcommands"
```

---

## Phase C — Demo script

### Task C.1: Replace `scripts/demo.sh` with `scripts/demo`

**Files:**
- Create: `scripts/demo` (executable)

The new file is mostly a port of `demo.sh` with two changes:
1. Stack management delegates to `scripts/stack up`/`scripts/stack down`.
2. Tracks whether the demo brought the stack up itself; only calls `down`
   in that case (so `scripts/stack up` then `scripts/demo` → demo
   leaves the stack running).

- [ ] **Step 1: Create the script**

Create `scripts/demo` with this content:

```bash
#!/usr/bin/env bash
# End-to-end demo: ensure demo stack is up, generate test data, build maps.
# Interrupt with Ctrl+C at any point — generated data is cleaned up; the
# stack is torn down only if this script brought it up.
#
# Usage:
#   scripts/demo                              # topology from config.local.yaml
#   scripts/demo --seed 7                     # reproducible run
#   scripts/demo --config config.local.yaml   # explicit config
#   scripts/demo --keep-stack                 # leave demo stack up after exit
#
# Flags:
#   --config PATH    Config file (default: config.local.yaml)
#   --seed N         Random seed (default: 50)
#   --no-cleanup     Leave generated data in Zabbix on exit
#   --keep-stack     Leave the demo stack up on exit (default: tear it down only if we started it)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

CONFIG="config.local.yaml"
GENERATE_ARGS=()
NO_CLEANUP=0
KEEP_STACK=0
METRICS_SEED="50"
METRICS_PID=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --config)     CONFIG="$2";                     shift 2 ;;
        --seed)       GENERATE_ARGS+=(--seed "$2")
                      METRICS_SEED="$2";               shift 2 ;;
        --no-cleanup) NO_CLEANUP=1;                    shift   ;;
        --keep-stack) KEEP_STACK=1;                    shift   ;;
        -h|--help)    sed -n '2,/^set -euo pipefail$/p' "$0" | sed 's/^# //; s/^#$//'; exit 0 ;;
        *)            echo "ERROR: unknown flag: $1" >&2; exit 1 ;;
    esac
done

if [ ! -d "$ROOT/.venv" ]; then
    echo "ERROR: .venv not found." >&2
    exit 1
fi
if [ ! -f "$ROOT/$CONFIG" ]; then
    echo "ERROR: config file not found: $CONFIG" >&2
    exit 1
fi

# ── Was the demo stack already up before we started? ─────────────────────────
# Direct API probe — independent of scripts/stack output formatting.
DEMO_STACK_OWNED=0
if ! curl -sf -X POST -H 'Content-Type: application/json' \
    -d '{"jsonrpc":"2.0","method":"apiinfo.version","id":1,"params":{}}' \
    http://localhost:8080/api_jsonrpc.php 2>/dev/null | grep -q '"result"'; then
    DEMO_STACK_OWNED=1
fi

DATA_GENERATED=0

teardown() {
    echo ""
    echo "==> Tearing down demo..."

    if [ -n "${METRICS_PID:-}" ]; then
        echo "==> Stopping metrics loop..."
        kill "$METRICS_PID" 2>/dev/null || true
    fi

    if [ "$DATA_GENERATED" -eq 1 ] && [ "$NO_CLEANUP" -eq 0 ]; then
        echo "==> Removing generated data..."
        "$ROOT/.venv/bin/zabbix-automap" generate \
            --config "$CONFIG" --cleanup --yes 2>/dev/null || true
    fi

    if [ "$DEMO_STACK_OWNED" -eq 1 ] && [ "$KEEP_STACK" -eq 0 ]; then
        echo "==> Stopping demo stack..."
        "$ROOT/scripts/stack" down 2>/dev/null || true
    fi

    echo "==> Done."
}

trap teardown EXIT INT TERM

echo "╔══════════════════════════════════════════════╗"
echo "║          zabbix-automap  demo                ║"
echo "╚══════════════════════════════════════════════╝"
echo ""
echo "==> [1/4] Ensuring demo stack is up..."
"$ROOT/scripts/stack" up

echo ""
echo "==> [2/4] Generating test hosts..."
"$ROOT/.venv/bin/zabbix-automap" generate \
    --config "$CONFIG" "${GENERATE_ARGS[@]+"${GENERATE_ARGS[@]}"}"
DATA_GENERATED=1

echo ""
echo "==> [3/4] Pushing initial metrics snapshot (seed=${METRICS_SEED})..."
"$ROOT/.venv/bin/zabbix-automap" metrics \
    --config "$CONFIG" --snapshot --seed "$METRICS_SEED"

echo ""
echo "==> [4/4] Building network maps..."
"$ROOT/.venv/bin/zabbix-automap" map --config "$CONFIG"

"$ROOT/.venv/bin/zabbix-automap" metrics \
    --config "$CONFIG" --loop --seed "$METRICS_SEED" &
METRICS_PID=$!

echo ""
echo "╔══════════════════════════════════════════════╗"
echo "║  Demo ready. Open Zabbix to explore maps.    ║"
echo "║                                              ║"
echo "║  http://localhost:8080  (Admin / zabbix)     ║"
echo "║                                              ║"
echo "║  Press Ctrl+C to clean up and shut down.     ║"
echo "╚══════════════════════════════════════════════╝"

while true; do sleep 60; done
```

- [ ] **Step 2: Make it executable**

```bash
chmod +x scripts/demo
```

- [ ] **Step 3: Verify the script parses**

```bash
bash -n scripts/demo
```

Expected: no output, exit 0 (syntax check passes).

- [ ] **Step 4: Smoke-test cold path (demo brings stack up + tears down)** *(requires Docker, ~2 min)*

```bash
scripts/stack down 2>/dev/null || true   # ensure cold
timeout 20 scripts/demo --no-cleanup 2>&1 | head -20 || true
```

The first ~20 seconds should show: `[1/4] Ensuring demo stack is up...`,
the stack going up, `[2/4] Generating test hosts...`. Killing
prematurely is OK — the trap should still run `scripts/stack down` and
print `==> Stopping demo stack...`. Verify the stack came down:

```bash
scripts/stack status | grep '^demo'
```

Expected: `demo  (8080): down`.

- [ ] **Step 5: Smoke-test hot path (demo reuses external stack)** *(requires Docker)*

```bash
scripts/stack up           # bring stack up externally
timeout 5 scripts/demo --no-cleanup 2>&1 | head -5 || true
scripts/stack status | grep '^demo'
```

Expected: demo's `[1/4] Ensuring demo stack is up...` prints `demo
stack already up (port 8080).` (no fresh `up`). After the timeout fires
and the trap runs, `scripts/stack status` still shows `demo  (8080): up`
(demo did NOT tear down a stack it didn't bring up).

- [ ] **Step 6: Tear down the manual stack**

```bash
scripts/stack down
```

- [ ] **Step 7: Commit**

```bash
git add scripts/demo
git commit -m "feat(scripts): demo delegates stack lifecycle to scripts/stack"
```

---

## Phase D — Cleanup obsolete scripts

### Task D.1: Delete the 11 obsolete scripts

**Files:**
- Delete: `scripts/qa.sh`
- Delete: `scripts/check.sh`
- Delete: `scripts/fix.sh`
- Delete: `scripts/test-unit.sh`
- Delete: `scripts/test-integration.sh`
- Delete: `scripts/test-visual.sh`
- Delete: `scripts/stack-up.sh`
- Delete: `scripts/stack-down.sh`
- Delete: `scripts/generate.sh`
- Delete: `scripts/map.sh`
- Delete: `scripts/cleanup.sh`
- Delete: `scripts/demo.sh`

(`demo.sh` is replaced by `demo` from C.1; the others are replaced by
subcommands of `qa`/`test`/`stack` from B.1-B.3.)

- [ ] **Step 1: Remove the files**

```bash
git rm scripts/qa.sh scripts/check.sh scripts/fix.sh \
       scripts/test-unit.sh scripts/test-integration.sh scripts/test-visual.sh \
       scripts/stack-up.sh scripts/stack-down.sh \
       scripts/generate.sh scripts/map.sh scripts/cleanup.sh \
       scripts/demo.sh
```

- [ ] **Step 2: Verify the directory listing**

```bash
ls scripts/
```

Expected: exactly 4 files: `demo`, `qa`, `stack`, `test`.

- [ ] **Step 3: Re-run the full QA gate against the new entry point**

```bash
scripts/qa
```

Expected: `ALL QA GATES PASSED`.

- [ ] **Step 4: Commit**

```bash
git commit -m "chore(scripts): remove 11 obsolete scripts (replaced by qa/test/stack/demo)"
```

---

## Phase E — Documentation

### Task E.1: Rebuild `CLAUDE.md` Scripts and Project Commands sections

**Files:**
- Modify: `CLAUDE.md`

Two surgical replacements: the Scripts table loses 8 rows and gains the
new 4-entry-point shape; the "Project Commands (raw)" block gets
canonical agent-greppable invocations.

- [ ] **Step 1: Replace the Scripts table**

In `CLAUDE.md`, find the `## Scripts` section. The current table has
12 entries (lines ~117-134). Replace the table from `| Script |
Purpose |` through the last `| ... |` row with:

```markdown
| Script | Purpose |
|---|---|
| `scripts/qa` | full shippable gate (lint + type + pylint + bandit + vulture + coverage + visual smoke; ~30s, no Docker) |
| `scripts/qa quick` | fast inner-loop verify (lint + format-check + mypy + unit pytest; ~10s, no Docker) |
| `scripts/qa fix` | auto-fix lint + format (writes files in place) |
| `scripts/test unit [pytest_args]` | unit tests (no Docker) |
| `scripts/test integration [pytest_args]` | integration tests against tests stack on 8081 (auto-managed) |
| `scripts/test visual [pytest_args]` | visual playwright tests; opens latest screenshots after |
| `scripts/stack up [--tests]` | bring up demo (8080) or with `--tests` the tests (8081) stack; idempotent |
| `scripts/stack down [--tests]` | stop the chosen stack; idempotent |
| `scripts/stack status` | print state of both stacks |
| `scripts/stack reset [--tests]` | down + up (drops volumes) |
| `scripts/demo [args]` | end-to-end demo on 8080 (uses demo stack); see `scripts/demo --help` |

### Demo vs tests stacks

Two physical Zabbix Docker stacks, separated by port and compose project
name so they never collide:

- **Demo stack** — port `8080`, project `zabbix-automap-demo`, compose
  file `docker-compose.demo.yml`. Owned by humans (UI inspection,
  `scripts/demo` runs).
- **Tests stack** — port `8081`, project `zabbix-automap-tests`, compose
  file `docker-compose.test.yml`. Owned by the pytest fixture
  `tests/integration/conftest.py::zabbix_stack`. The fixture is
  cooperative: if 8081 is already healthy at session start, it reuses
  and does NOT tear down at session end; otherwise it brings up + tears
  down (CI clean state).

Local fast loop: `scripts/stack up --tests` once → `scripts/test
integration` reruns at near-zero cost (no cold-start). CI: just
`scripts/test integration` (fixture handles full lifecycle).
```

- [ ] **Step 2: Replace the Project Commands (raw) block**

In `CLAUDE.md`, find the `## Project Commands (raw)` section (around
line ~140). Replace its body with:

````markdown
```bash
# Inner-loop verify (run after every change, ~10s)
scripts/qa quick

# Auto-fix lint + format
scripts/qa fix

# Full QA gate before push/merge
scripts/qa

# Tests
scripts/test unit                  # unit-only, no Docker
scripts/test integration           # integration tests on 8081
scripts/test visual                # visual playwright on 8081 + screenshots

# Stacks
scripts/stack up                   # demo stack (8080) for human inspection
scripts/stack up --tests           # tests stack (8081) for fast pytest reruns
scripts/stack status               # both stacks at once
scripts/stack down [--tests]
scripts/stack reset [--tests]      # down + up (drops volumes)

# End-to-end demo (manages its own stack)
scripts/demo

# Pipeline (run directly via the Python CLI when you want manual control)
.venv/bin/zabbix-automap map --config config.yaml
.venv/bin/zabbix-automap generate --config config.yaml
.venv/bin/zabbix-automap metrics --config config.yaml --snapshot
.venv/bin/zabbix-automap generate --config config.yaml --cleanup --yes
```
````

- [ ] **Step 3: Verify `CLAUDE.md` has no stale references**

```bash
grep -n 'scripts/.*\.sh' CLAUDE.md
```

Expected: no matches.

- [ ] **Step 4: Commit**

```bash
git add CLAUDE.md
git commit -m "docs(claude): rebuild Scripts table + Project Commands block for new tooling"
```

### Task E.2: Update `README.md`, `docs/architecture.md`, `docs/developer-guide.md`, `docs/user-guide.md`

**Files:**
- Modify: `README.md`
- Modify: `docs/architecture.md`
- Modify: `docs/developer-guide.md`
- Modify: `docs/user-guide.md`

- [ ] **Step 1: Find every stale reference**

```bash
grep -n 'scripts/[a-z-]*\.sh' README.md docs/architecture.md \
    docs/developer-guide.md docs/user-guide.md
```

Use this list to drive the edits below.

- [ ] **Step 2: `README.md`**

In `README.md`, replace `scripts/demo.sh` with `scripts/demo` (line ~55).
Replace `scripts/qa.sh` with `scripts/qa` (lines ~101, ~104).

- [ ] **Step 3: `docs/architecture.md`**

In `docs/architecture.md`, replace `scripts/qa.sh` with `scripts/qa`
(line ~217).

- [ ] **Step 4: `docs/developer-guide.md`**

In `docs/developer-guide.md`:
- Line ~171: replace `scripts/qa.sh` with `scripts/qa`.
- Line ~186: replace `scripts/check.sh` with `scripts/qa quick`.

If the surrounding prose says "the fast subset", keep it — the new
command name preserves the meaning.

- [ ] **Step 5: `docs/user-guide.md`**

In `docs/user-guide.md`, replace `scripts/demo.sh` with `scripts/demo`
(line ~341).

- [ ] **Step 6: Verify no stale references remain anywhere**

```bash
grep -rn 'scripts/[a-z-]*\.sh' README.md docs/ CLAUDE.md
```

Expected: no matches.

- [ ] **Step 7: Re-run the full gate to make sure no test depended on a deleted script**

```bash
scripts/qa
```

Expected: `ALL QA GATES PASSED`.

- [ ] **Step 8: Commit**

```bash
git add README.md docs/architecture.md docs/developer-guide.md docs/user-guide.md
git commit -m "docs: update README + docs/ for new 4-entry-point script layout"
```

---

## Phase F — Final manual smoke

### Task F.1: Walk the Definition-of-Done checklist

**Files:** none (manual verification only)

- [ ] **Step 1: 4 scripts in `scripts/`**

```bash
ls scripts/
```

Expected: exactly `demo`, `qa`, `stack`, `test` (no `.sh` extensions).

- [ ] **Step 2: Zero `*.sh` references in repo docs**

```bash
grep -rn 'scripts/[a-z-]*\.sh' README.md docs/ CLAUDE.md src/ tests/ \
    || echo "no stale .sh references"
```

Expected: prints `no stale .sh references`.

- [ ] **Step 3: `scripts/qa` (full) passes**

```bash
scripts/qa
```

Expected: `ALL QA GATES PASSED`.

- [ ] **Step 4: `scripts/test integration` against an externally-started stack** *(requires Docker)*

```bash
scripts/stack down --tests 2>/dev/null || true
scripts/stack up --tests
scripts/test integration
scripts/stack status
```

Expected: integration tests pass; `tests (8081): up` after the run
(stack was reused, not torn down).

- [ ] **Step 5: `scripts/test integration` cold-start** *(requires Docker)*

```bash
scripts/stack down --tests
scripts/test integration tests/integration/test_pipeline.py
scripts/stack status
```

Expected: tests pass; `tests (8081): down` after the run (fixture
brought the stack up + tore it down).

- [ ] **Step 6: Concurrent demo + tests stacks** *(requires Docker)*

```bash
scripts/stack up         # demo on 8080
scripts/stack up --tests # tests on 8081
scripts/stack status
scripts/test integration tests/integration/test_pipeline.py
scripts/stack status
```

Expected: status shows both `demo  (8080): up` and `tests (8081): up`;
the integration test run does not interfere with the demo stack; final
status still shows both up.

- [ ] **Step 7: Tear down both stacks**

```bash
scripts/stack down
scripts/stack down --tests
scripts/stack status
```

Expected: both lines say `down`.

- [ ] **Step 8: `scripts/demo` end-to-end** *(requires Docker, ~3 min)*

```bash
scripts/demo --no-cleanup --keep-stack &
DEMO_PID=$!
sleep 90   # wait for full pipeline to complete
curl -sf http://localhost:8080/ | head -3
kill "$DEMO_PID"
wait "$DEMO_PID" 2>/dev/null || true
scripts/stack status
scripts/stack down
```

Expected: HTTP 200 from Zabbix at 8080; demo prints all four step
banners; after killing demo the stack stays up (`--keep-stack`);
`scripts/stack down` cleanly stops it.

- [ ] **Step 9: Final commit (no-op if nothing changed)**

```bash
git status
```

If working tree is clean, no commit is needed. The DoD smoke checklist
itself does not produce code changes — it only verifies the previously
committed work.

---

## Definition of Done

- [ ] Exactly 4 scripts in `scripts/`: `qa`, `test`, `stack`, `demo` (no
      `.sh` extensions).
- [ ] 11 old scripts removed: `qa.sh`, `check.sh`, `fix.sh`, `stack-up.sh`,
      `stack-down.sh`, `test-unit.sh`, `test-integration.sh`,
      `test-visual.sh`, `generate.sh`, `map.sh`, `cleanup.sh`, plus
      `demo.sh` (renamed).
- [ ] Zero references to deleted script names in `CLAUDE.md`,
      `README.md`, `docs/`, `tests/`, `src/`.
- [ ] `scripts/qa` (full) passes.
- [ ] `scripts/test integration` passes against tests stack on 8081
      (both cold-start and external-stack reuse paths).
- [ ] `scripts/stack up` (8080) and `scripts/test integration` (8081)
      running in parallel — neither breaks.
- [ ] `scripts/demo` runs end-to-end on 8080 without affecting the test
      stack on 8081.
- [ ] `ZABBIX_URL` env var default points at 8081; manual override still
      works.
- [ ] `CLAUDE.md` "Scripts" section reflects the 4-entry-point table and
      documents the 8080 vs 8081 ownership split.
- [ ] `CLAUDE.md` "Project Commands (raw)" block contains the 10
      canonical invocations (qa quick/full/fix; test
      unit/integration/visual; stack up/status; stack up --tests; demo)
      as a single greppable code block.
