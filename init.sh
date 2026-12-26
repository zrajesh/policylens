#!/usr/bin/env bash
# Starts PolicyLens from scratch and checks it works. Safe to run repeatedly.
# Every build run and every evaluator runs this first. Extend it as the project grows.
set -euo pipefail
cd "$(dirname "$0")"

# A local run is development unless the caller says otherwise; the app itself has no default.
export APP_ENV="${APP_ENV:-development}"

echo "1/5 Installing dependencies"
command -v uv >/dev/null || { curl -LsSf https://astral.sh/uv/install.sh | sh; export PATH="$HOME/.local/bin:$PATH"; }
uv sync --frozen 2>/dev/null || uv sync
(cd frontend && (npm ci --no-audit --no-fund || npm install --no-audit --no-fund))

echo "2/5 Starting services"
# PG_PORT moves the local Postgres; the database URLs follow it unless they are set explicitly.
if [ -n "${PG_PORT:-}" ]; then
  export DATABASE_URL="${DATABASE_URL:-postgresql+asyncpg://policylens@localhost:${PG_PORT}/policylens}"
  export TEST_DATABASE_URL="${TEST_DATABASE_URL:-postgresql+asyncpg://policylens@localhost:${PG_PORT}/policylens_test}"
fi
# Docker Compose when available, otherwise locally installed services (see scripts/services.sh).
./scripts/services.sh

echo "3/5 Migrating the database"
uv run alembic upgrade head

echo "4/5 Seeding synthetic data"
# Added when seed data exists (synthetic only)

echo "5/5 Smoke test"
./scripts/smoke-test.sh

echo "Ready."
