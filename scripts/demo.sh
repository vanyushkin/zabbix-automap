#!/usr/bin/env bash
# End-to-end demo: start Zabbix, generate test data, build maps.
# Interrupt with Ctrl+C at any point — the stack and generated data are cleaned up.
#
# Usage:
#   scripts/demo.sh                              # 50 hosts, datacenter preset
#   scripts/demo.sh --count 20 --seed 7         # custom count / seed
#   scripts/demo.sh --config config.local.yaml  # explicit config
#
# Flags (optional):
#   --config PATH   Config file (default: config.local.yaml)
#   --count N       Number of hosts to generate (default: from config)
#   --seed N        Random seed (default: from config)
#   --no-cleanup    Leave data in Zabbix on exit (don't clean up)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# ── Argument parsing ──────────────────────────────────────────────────────────
CONFIG="config.local.yaml"
GENERATE_ARGS=()
NO_CLEANUP=0
METRICS_SEED="50"
METRICS_PID=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --config)   CONFIG="$2";                     shift 2 ;;
        --count)    GENERATE_ARGS+=(--count "$2");   shift 2 ;;
        --seed)     GENERATE_ARGS+=(--seed  "$2")
                    METRICS_SEED="$2";               shift 2 ;;
        --no-cleanup) NO_CLEANUP=1;                  shift   ;;
        *) echo "Unknown flag: $1"; exit 1 ;;
    esac
done

# ── Prerequisites ─────────────────────────────────────────────────────────────
if ! command -v docker &> /dev/null; then
    echo "ERROR: docker not found. Install Docker Desktop."
    exit 1
fi
if [ ! -d "$ROOT/.venv" ]; then
    echo "ERROR: .venv not found. Run: python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'"
    exit 1
fi
if [ ! -f "$ROOT/$CONFIG" ]; then
    echo "ERROR: config file not found: $CONFIG"
    exit 1
fi

# ── Cleanup handler ───────────────────────────────────────────────────────────
STACK_STARTED=0
DATA_GENERATED=0

teardown() {
    echo ""
    echo "==> Tearing down demo..."

    if [ -n "${METRICS_PID:-}" ]; then
        echo "==> Stopping metrics loop..."
        kill "$METRICS_PID" 2>/dev/null || true
    fi

    if [ "$DATA_GENERATED" -eq 1 ] && [ "$NO_CLEANUP" -eq 0 ]; then
        echo "==> Removing generated data..."
        "$ROOT/.venv/bin/zabbix-automap" generate \
            --config "$CONFIG" --cleanup --yes 2>/dev/null || true
    fi

    if [ "$STACK_STARTED" -eq 1 ]; then
        echo "==> Stopping Zabbix stack..."
        docker compose -f docker-compose.test.yml down -v 2>/dev/null || true
    fi

    echo "==> Done."
}

trap teardown EXIT INT TERM

# ── Step 1: start stack ───────────────────────────────────────────────────────
echo "╔══════════════════════════════════════════════╗"
echo "║          zabbix-automap  demo                ║"
echo "╚══════════════════════════════════════════════╝"
echo ""
echo "==> [1/4] Starting Zabbix stack..."
docker compose -f docker-compose.test.yml up -d
STACK_STARTED=1

echo "==> Waiting for Zabbix API..."
DEADLINE=$((SECONDS + 300))
while [ $SECONDS -lt $DEADLINE ]; do
    RESULT=$(curl -sf -X POST http://localhost:8080/api_jsonrpc.php \
        -H 'Content-Type: application/json' \
        -d '{"jsonrpc":"2.0","method":"apiinfo.version","id":1,"params":{}}' 2>/dev/null || true)
    if echo "$RESULT" | grep -q '"result"'; then
        echo ""
        echo "    Zabbix ready at http://localhost:8080  (Admin / zabbix)"
        break
    fi
    printf "."
    sleep 2
done
if ! echo "$RESULT" | grep -q '"result"'; then
    echo ""
    echo "ERROR: Zabbix did not become ready within 300s."
    exit 1
fi

# ── Step 2: generate test data ────────────────────────────────────────────────
echo ""
echo "==> [2/4] Generating test hosts..."
"$ROOT/.venv/bin/zabbix-automap" generate \
    --config "$CONFIG" "${GENERATE_ARGS[@]+"${GENERATE_ARGS[@]}"}"
DATA_GENERATED=1

# ── Step 3: push initial metrics snapshot ─────────────────────────────────────
echo ""
echo "==> [3/4] Pushing initial metrics snapshot (seed=${METRICS_SEED})..."
"$ROOT/.venv/bin/zabbix-automap" metrics \
    --config "$CONFIG" --snapshot --seed "$METRICS_SEED"

# ── Step 4: build maps ─────────────────────────────────────────────────────────
echo ""
echo "==> [4/4] Building network maps..."
"$ROOT/.venv/bin/zabbix-automap" map --config "$CONFIG"

# ── Start metrics loop in background ──────────────────────────────────────────
"$ROOT/.venv/bin/zabbix-automap" metrics \
    --config "$CONFIG" --loop --seed "$METRICS_SEED" &
METRICS_PID=$!

# ── Done ──────────────────────────────────────────────────────────────────────
echo ""
echo "╔══════════════════════════════════════════════╗"
echo "║  Demo ready. Open Zabbix to explore maps.    ║"
echo "║                                              ║"
echo "║  http://localhost:8080  (Admin / zabbix)     ║"
echo "║                                              ║"
echo "║  Press Ctrl+C to clean up and shut down.     ║"
echo "╚══════════════════════════════════════════════╝"

# Keep running until interrupted
while true; do sleep 60; done
