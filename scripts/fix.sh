#!/usr/bin/env bash
# Auto-fix lint violations and reformat code in place.
# Usage: scripts/fix.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -d ".venv" ]; then
    echo "ERROR: .venv not found. Run: python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'"
    exit 1
fi

echo "==> ruff check --fix"
.venv/bin/ruff check --fix .

echo ""
echo "==> ruff format"
.venv/bin/ruff format .

echo ""
echo "Done. Run scripts/qa.sh to verify."
