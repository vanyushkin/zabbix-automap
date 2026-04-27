#!/usr/bin/env bash
# Static analysis only: lint, format check, type check.
# Usage: scripts/qa.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -d ".venv" ]; then
    echo "ERROR: .venv not found. Run: python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'"
    exit 1
fi

echo "==> ruff lint"
.venv/bin/ruff check .

echo ""
echo "==> ruff format check"
.venv/bin/ruff format --check .

echo ""
echo "==> mypy"
.venv/bin/mypy .

echo ""
echo "==> pylint"
.venv/bin/pylint src/zabbix_automap

echo ""
echo "QA passed."
