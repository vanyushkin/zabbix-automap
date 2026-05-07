#!/usr/bin/env bash
# Run visual Playwright tests and open the resulting screenshots.
# Docker stack is started and stopped automatically by pytest.
# Each run saves screenshots to a timestamped subdirectory so old runs are preserved.
# Usage: scripts/test-visual.sh [pytest args...]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

SCREENSHOTS_BASE="tests/integration/screenshots"

if [ ! -d ".venv" ]; then
    echo "ERROR: .venv not found. Run: python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'"
    exit 1
fi

if ! command -v docker &> /dev/null; then
    echo "ERROR: docker not found. Install Docker Desktop to run visual tests."
    exit 1
fi

echo "==> Visual tests (Docker stack managed automatically)"
.venv/bin/pytest tests/integration/test_visual.py -v "$@"

# Find the most recent run directory (newest timestamp subdirectory)
LATEST_DIR="$(ls -td "$SCREENSHOTS_BASE"/[0-9]* 2>/dev/null | head -1)"

if [ -n "$LATEST_DIR" ] && ls "$LATEST_DIR"/*.png 2>/dev/null | head -1 > /dev/null; then
    echo ""
    echo "==> Opening screenshots from $LATEST_DIR/"
    open "$LATEST_DIR"/*.png 2>/dev/null || echo "(Cannot open screenshots automatically — check $LATEST_DIR/)"
else
    echo "(No screenshots found)"
fi
