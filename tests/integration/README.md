# Integration Tests

Docker must be running. The test suite manages the Zabbix 7.2 stack (MySQL + server + web) automatically.

## Run

```bash
pytest tests/integration/ -v
```

Screenshots from visual tests are written to `tests/integration/screenshots/`.

## Override defaults

By default the suite connects to `http://localhost:8080` with `Admin`/`zabbix`. Override with env vars:

```bash
ZABBIX_URL=http://localhost:8080 ZABBIX_USER=Admin ZABBIX_PASSWORD=zabbix pytest tests/integration/ -v
# or with an API token:
ZABBIX_TOKEN=mytoken pytest tests/integration/ -v
```

## Cleanup

The suite tears down the stack after each session. To stop manually:

```bash
docker compose -f docker-compose.test.yml down -v
```
