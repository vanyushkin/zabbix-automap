# Integration Tests

Requires a local Zabbix 7.x instance.

## Quick start with Docker

```bash
docker compose -f docker-compose.test.yml up -d
# Wait ~60 seconds for Zabbix to start
# Open http://localhost:8080 (Admin/zabbix), create an API token
export ZABBIX_URL=http://localhost:8080
export ZABBIX_TOKEN=<your-token>
pytest tests/integration/ -v
```

## Cleanup

```bash
docker compose -f docker-compose.test.yml down -v
```
