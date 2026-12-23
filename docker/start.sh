#!/bin/sh
set -eu

alembic upgrade head
if [ "${SEED_DEMO_TASKS:-false}" = true ]; then
    python -m app.db.seed_demo
fi

exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
