# Integration Tests

Docker must be running. Two physical Zabbix 7.x stacks live side-by-side and
never collide:

| Stack | Port | Compose project | Compose file | Owner |
|---|---|---|---|---|
| **Demo** | `8080` | `zabbix-automap-demo` | `docker-compose.demo.yml` | Humans (UI inspection, `scripts/demo` runs) |
| **Tests** | `8081` | `zabbix-automap-tests` | `docker-compose.test.yml` | The `zabbix_stack` fixture in `conftest.py` |

The integration suite always targets the **tests** stack.

## Run

```bash
.venv/bin/pytest tests/integration/ -v
# or via the wrapper that auto-opens the latest screenshots:
scripts/test integration
scripts/test visual
```

Screenshots from visual tests are written to `tests/integration/screenshots/`.

## Fixture lifecycle

`tests/integration/conftest.py::zabbix_stack` is **cooperative**:

- If 8081 is already healthy at session start, the fixture **reuses** the
  running stack and does NOT tear it down at session end.
- If 8081 is cold, the fixture brings the stack up and tears it down at
  session end (CI clean-state behaviour).

This makes the local fast loop:

```bash
scripts/stack up --tests          # one-shot warm-up (or skip — fixture will start it)
scripts/test integration          # rerun pytest at near-zero cold-start cost
```

CI just runs `scripts/test integration` — the fixture handles the full
lifecycle.

## Test data cleanup

Two ways to wipe state between runs:

- **`scripts/test clean-state`** — pure-API. Deletes only test-tagged hosts,
  marker-described maps, and orphan `Automap_*` images. Idempotent. No
  Docker actions; safe under auto mode and on shared infrastructure. The
  recommended everyday tool.
- **`scripts/stack reset --tests`** — destructive. Drops Docker volumes and
  recreates the database. Required only when DB schema changes; needs
  explicit human approval in auto mode.

## Override defaults

By default the suite connects to `http://localhost:8081` with
`Admin`/`zabbix`. Override with environment variables:

```bash
ZABBIX_URL=http://localhost:8081 ZABBIX_USER=Admin ZABBIX_PASSWORD=zabbix \
  .venv/bin/pytest tests/integration/ -v
# or with an API token:
ZABBIX_TOKEN=mytoken .venv/bin/pytest tests/integration/ -v
```

## Manual stack control

```bash
scripts/stack up --tests          # bring up tests stack on 8081
scripts/stack status              # show state of both stacks
scripts/stack down --tests        # stop the tests stack
scripts/stack reset --tests       # destructive: down + up, drops volumes
```
