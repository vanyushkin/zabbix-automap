# zabbix-automap

CLI tool that automatically generates and maintains Zabbix network maps from host inventory fields, host groups, and macros. Produces hierarchical drill-down maps and a single global overview map.

## Features

- **Two grouping strategies** — group hosts by inventory fields (location/city/VLAN) or by slash-separated host groups
- **Hierarchical drill-down maps** — each container level becomes a separate Zabbix map linked from its parent
- **Topology links** — inter-gateway links with live bps labels resolved via `{$AUTOMAP_PEER}` macro, inventory field, or fallback to Internet node
- **Idempotent** — re-running updates existing maps in place, never creates duplicates
- **Test data generator** — populate a Zabbix instance with realistic multi-datacenter topology for testing

## Requirements

- Python 3.11+
- Zabbix 7.x (tested with 7.2)

## Quick start

```bash
git clone <repo>
cd zabbix-automap

# Install (editable, includes dev tools)
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

# Configure
cp config.example.yaml config.yaml
# Edit config.yaml — set zabbix.url and api_token

# Build maps
python -m zabbix_automap map --config config.yaml
```

## CLI reference

### `map` — build network maps

```
python -m zabbix_automap map [OPTIONS]
```

| Option | Default | Description |
|--------|---------|-------------|
| `--config`, `-c` | `config.yaml` | Path to YAML config |
| `--dry-run` | false | Print actions without writing to Zabbix |

### `generate` — create test data

```
python -m zabbix_automap generate [OPTIONS]
```

| Option | Default | Description |
|--------|---------|-------------|
| `--config`, `-c` | `config.yaml` | Path to YAML config |
| `--preset` | from config | `datacenter` / `flat` / `mixed` |
| `--count` | from config | Number of hosts to generate |
| `--seed` | from config | Integer seed for reproducible output |
| `--cleanup` | false | Delete all generated hosts and maps |
| `--yes`, `-y` | false | Skip confirmation prompt for `--cleanup` |

## Configuration

Copy `config.example.yaml` and edit. Minimal required fields:

```yaml
zabbix:
  url: "https://zabbix.example.com"
  api_token: "your-api-token"   # or use user + password

grouping:
  strategy: "inventory"
  levels:
    - inventory_field: "location"
    - inventory_field: "site_city"
    - inventory_field: "tag"
```

Full reference: [docs/user-guide.md](docs/user-guide.md)

## Documentation

| Document | Contents |
|----------|----------|
| [docs/user-guide.md](docs/user-guide.md) | Installation, config reference, usage examples |
| [docs/architecture.md](docs/architecture.md) | System design, data flow, module responsibilities |
| [docs/developer-guide.md](docs/developer-guide.md) | Dev setup, testing, extending the tool |

## Running tests

```bash
# Unit tests (no Zabbix required)
pytest tests/unit/ -v

# Integration tests (requires a running Zabbix instance)
docker compose -f docker-compose.test.yml up -d
export ZABBIX_URL=http://localhost:8080
export ZABBIX_TOKEN=<token>
pytest tests/integration/ -v

# Lint + type check
ruff check .
ruff format --check .
mypy .
```

## License

MIT
