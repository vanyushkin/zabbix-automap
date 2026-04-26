#!/usr/bin/env bash
# Stop and remove the local Zabbix Docker stack (including volumes).
# Usage: scripts/stack-down.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "==> Stopping Zabbix stack and removing volumes..."
docker compose -f docker-compose.test.yml down -v
echo "==> Done."
