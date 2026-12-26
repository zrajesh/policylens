#!/usr/bin/env bash
# Fastest check that the app and its local services work: every service answers, the database is
# migrated to head, backend health reports the database up, and the frontend builds.
# SMOKE_SKIP_FRONTEND=1 skips the frontend build (CI builds it in its own job).
set -euo pipefail
cd "$(dirname "$0")/.."
APP_ENV="${APP_ENV:-development}" INNGEST_DEV=1 PYTHONPATH=. uv run python scripts/smoke_check.py
if [ "${SMOKE_SKIP_FRONTEND:-0}" != "1" ]; then
  (cd frontend && npm run build >/dev/null) && echo "frontend ok: build"
fi
