#!/usr/bin/env bash
set -euo pipefail

export PYTHONPATH="/app/backend:/app"
cd /app/backend

echo "[driftgate] Running Alembic database migrations..."
uv run --no-sync alembic upgrade head

echo "[driftgate] Starting unified cloud plane on port ${PORT:-8000}..."
exec uv run --no-sync uvicorn driftgate.api.app:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 1
