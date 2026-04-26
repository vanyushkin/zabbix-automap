#!/usr/bin/env bash
# Start the local Zabbix Docker stack for manual testing.
# Web UI: http://localhost:8080  Login: Admin / zabbix
# Usage: scripts/stack-up.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if ! command -v docker &> /dev/null; then
    echo "ERROR: docker not found. Install Docker Desktop."
    exit 1
fi

echo "==> Starting Zabbix stack..."
docker compose -f docker-compose.test.yml up -d

echo "==> Waiting for Zabbix API to be ready..."
DEADLINE=$((SECONDS + 300))
while [ $SECONDS -lt $DEADLINE ]; do
    RESULT=$(curl -sf -X POST http://localhost:8080/api_jsonrpc.php \
        -H 'Content-Type: application/json' \
        -d '{"jsonrpc":"2.0","method":"apiinfo.version","id":1,"params":{}}' 2>/dev/null || true)
    if echo "$RESULT" | grep -q '"result"'; then
        echo ""
        echo "==> Zabbix ready at http://localhost:8080  (Admin / zabbix)"
        echo "    Stop with: scripts/stack-down.sh"
        exit 0
    fi
    printf "."
    sleep 2
done

echo ""
echo "ERROR: Zabbix did not become ready within 300s."
echo "Check logs: docker compose -f docker-compose.test.yml logs"
exit 1
