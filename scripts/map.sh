#!/usr/bin/env bash
# Build Zabbix network maps from host inventory.
# Requires a running Zabbix instance (scripts/stack-up.sh).
# Usage: scripts/map.sh [options]
# Options (passed directly to the CLI):
#   --config PATH    Config file (default: config.yaml)
#   --dry-run        Print actions without writing to Zabbix
# Examples:
#   scripts/map.sh
#   scripts/map.sh --dry-run
#   scripts/map.sh --config config.local.yaml
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -d ".venv" ]; then
    echo "ERROR: .venv not found. Run: python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'"
    exit 1
fi

.venv/bin/python -m zabbix_automap map "$@"
