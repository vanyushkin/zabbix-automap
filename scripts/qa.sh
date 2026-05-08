#!/usr/bin/env bash
# All QA gates. NO suppressions allowed in source code.
# This script is the source of truth for "is this branch shippable?"
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -d ".venv" ]; then
    echo "ERROR: .venv not found. Run: python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'"
    exit 1
fi

echo "==> compileall"
.venv/bin/python -m compileall -q src tests

echo
echo "==> ruff check"
.venv/bin/ruff check src tests

echo
echo "==> ruff format --check"
.venv/bin/ruff format --check src tests

echo
echo "==> mypy"
.venv/bin/mypy src tests

echo
echo "==> pylint"
.venv/bin/pylint src/ tests/

echo
echo "==> bandit"
.venv/bin/bandit -r src/ -ll

echo
echo "==> vulture"
.venv/bin/vulture src/ vulture_whitelist.py --min-confidence 80

echo
echo "==> pip-audit"
.venv/bin/pip-audit || echo "(advisories don't block; review manually)"

echo
echo "==> deptry"
.venv/bin/deptry src/

echo
echo "==> pytest with coverage"
# Visual tests are intentionally excluded from the QA gate — they exercise the
# renderer end-to-end via Playwright + Chromium and are owned by
# scripts/test-visual.sh as a separate verification step that requires Docker
# and a running Zabbix stack. The unit + non-visual integration suite hits
# >= 90% coverage on its own.
.venv/bin/pytest -q \
    --ignore=tests/integration/test_visual.py \
    --cov=zabbix_automap --cov-report=term-missing --cov-fail-under=90

echo
echo "==> visual smoke (1 case)"
.venv/bin/pytest tests/integration/test_visual_smoke.py -q

echo
echo "==> ALL QA GATES PASSED"
