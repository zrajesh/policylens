# CI evidence (feature 0.6)

The workflow is `.github/workflows/ci.yml`: backend (ruff, mypy, pytest with Postgres, Redis and
Qdrant service containers, smoke), frontend (oxlint, tsc, vitest, build with the bundle budget,
Playwright with axe), secrets (gitleaks over the full history) and audit (npm audit, pip-audit).
Every action is pinned to a commit SHA. `tests/test_acceptance_0_6.py` keeps that shape.

## 1. CI runs on every push to main and is green

- Green run before this feature's changes: https://github.com/zrajesh/policylens/actions/runs/51945774935

## 2. A deliberately failing test makes CI red (shown once, then reverted)

Pending.

## 3. Bundle budget over the limit fails CI

Pending. `frontend/scripts/__tests__/check-bundle-budget.test.ts` also shows the check failing over
its limit on every run.
