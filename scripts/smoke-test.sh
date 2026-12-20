#!/usr/bin/env bash
# Fastest check that the app starts: backend health responds and the frontend builds.
set -euo pipefail
cd "$(dirname "$0")/.."
INNGEST_DEV=1 uv run python - <<'PY'
from fastapi.testclient import TestClient
import main
client = TestClient(main.app)
paths = ["/api/v1/health", "/api/health"]
for p in paths:
    r = client.get(p)
    if r.status_code == 200:
        print(f"backend ok: {p}")
        break
else:
    raise SystemExit("backend health check failed")
PY
(cd frontend && npm run build >/dev/null) && echo "frontend ok: build"
