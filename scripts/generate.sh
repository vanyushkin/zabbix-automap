#!/usr/bin/env bash
# Generate test hosts in Zabbix. Requires a running Zabbix instance (scripts/stack-up.sh).
# Usage: scripts/generate.sh [options]
# Options (passed directly to the CLI):
#   --config PATH          Config file (default: config.yaml)
#   --preset datacenter|flat|mixed
#   --count N              Number of hosts to generate
#   --seed N               Random seed for reproducible data
# Examples:
#   scripts/generate.sh
#   scripts/generate.sh --preset flat --count 10 --seed 42
#   scripts/generate.sh --config config.local.yaml --preset mixed
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -d ".venv" ]; then
    echo "ERROR: .venv not found. Run: python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'"
    exit 1
fi

.venv/bin/python -m zabbix_automap generate "$@"
