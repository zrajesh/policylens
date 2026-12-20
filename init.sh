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
# Docker Compose when available, otherwise locally installed services (see scripts/services.sh).
./scripts/services.sh

echo "3/5 Migrating the database"
uv run alembic upgrade head

echo "4/5 Seeding synthetic data"
# Added when seed data exists (synthetic only)

echo "5/5 Smoke test"
./scripts/smoke-test.sh

echo "Ready."
