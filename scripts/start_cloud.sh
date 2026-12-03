#!/usr/bin/env bash
set -euo pipefail

export PORT="${PORT:-8000}"
export PYTHONPATH="/app/backend:/app"
export VENDOR_SIM_URL="${VENDOR_SIM_URL:-http://127.0.0.1:8001}"
export CONSUMER_DEMO_URL="${CONSUMER_DEMO_URL:-http://127.0.0.1:8002}"
export DRIFTGATE_INGEST_BASE="${DRIFTGATE_INGEST_BASE:-http://127.0.0.1:${PORT}}"

cd /app/backend

echo "[driftgate] Running Alembic database migrations..."
uv run --no-sync alembic upgrade head

echo "[driftgate] Starting unified cloud plane on port ${PORT}..."
exec uv run --no-sync uvicorn driftgate.api.app:app --host 0.0.0.0 --port "${PORT}" --workers 1
