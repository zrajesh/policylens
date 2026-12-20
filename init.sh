#!/usr/bin/env bash
# Starts PolicyLens from scratch and checks it works. Safe to run repeatedly.
# Every build run and every evaluator runs this first. Extend it as the project grows.
set -euo pipefail
cd "$(dirname "$0")"

echo "1/5 Installing dependencies"
command -v uv >/dev/null || { curl -LsSf https://astral.sh/uv/install.sh | sh; export PATH="$HOME/.local/bin:$PATH"; }
uv sync --frozen 2>/dev/null || uv sync
(cd frontend && (npm ci --no-audit --no-fund || npm install --no-audit --no-fund))

echo "2/5 Starting services"
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  (docker compose version >/dev/null 2>&1 && docker compose up -d qdrant inngest) || docker-compose up -d qdrant inngest
else
  echo "Docker not available: tests use simulators and locally installed services (see scripts/smoke-test.sh)."
fi

echo "3/5 Migrating the database"
# Added by feature 0.2 (alembic upgrade head)

echo "4/5 Seeding synthetic data"
# Added when seed data exists (synthetic only)

echo "5/5 Smoke test"
./scripts/smoke-test.sh

echo "Ready."
