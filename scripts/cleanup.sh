#!/usr/bin/env bash
# Remove all generated test hosts and maps from Zabbix.
# Requires a running Zabbix instance (scripts/stack-up.sh).
# Usage: scripts/cleanup.sh [--config PATH]
# Examples:
#   scripts/cleanup.sh
#   scripts/cleanup.sh --config config.local.yaml
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -d ".venv" ]; then
    echo "ERROR: .venv not found. Run: python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'"
    exit 1
fi

echo "==> Removing generated test data from Zabbix..."
.venv/bin/python -m zabbix_automap generate --cleanup --yes "$@"
