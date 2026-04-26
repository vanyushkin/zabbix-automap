#!/usr/bin/env bash
# Run integration tests. Docker stack is started and stopped automatically by pytest.
# Usage: scripts/test-integration.sh [pytest args...]
# Examples:
#   scripts/test-integration.sh                        # all integration tests
#   scripts/test-integration.sh -v                     # verbose
#   scripts/test-integration.sh tests/integration/test_pipeline.py  # single file
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -d ".venv" ]; then
    echo "ERROR: .venv not found. Run: python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'"
    exit 1
fi

if ! command -v docker &> /dev/null; then
    echo "ERROR: docker not found. Install Docker Desktop to run integration tests."
    exit 1
fi

echo "==> Integration tests (Docker stack managed automatically)"
.venv/bin/pytest tests/integration/ -v "$@"
