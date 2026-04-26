#!/usr/bin/env bash
# Run unit tests. No Zabbix or Docker required.
# Usage: scripts/test-unit.sh [pytest args...]
# Examples:
#   scripts/test-unit.sh                          # all unit tests
#   scripts/test-unit.sh -v                       # verbose
#   scripts/test-unit.sh tests/unit/builder/      # specific module
#   scripts/test-unit.sh --cov --cov-report=term  # with coverage
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -d ".venv" ]; then
    echo "ERROR: .venv not found. Run: python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'"
    exit 1
fi

.venv/bin/pytest tests/unit/ "$@"
