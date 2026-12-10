#!/usr/bin/env bash
set -e

export FLASK_APP=run.py

if [ -n "$FLASK_ENV" ]; then
  export FLASK_ENV="$FLASK_ENV"
fi

# Run database migrations if migrations directory exists
if [ -d "migrations" ]; then
  flask db upgrade || true
fi

# Seed sample data if SEED_SAMPLE_DATA=true
if [ "${SEED_SAMPLE_DATA:-false}" = "true" ]; then
  flask seed-data || true
fi

# Start Gunicorn on Azure App Service port
PORT="${PORT:-8000}"
exec gunicorn --bind="0.0.0.0:${PORT}" --workers=2 --threads=4 --timeout=120 "run:app"