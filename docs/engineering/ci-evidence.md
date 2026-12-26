# CI evidence (feature 0.6)

The workflow is `.github/workflows/ci.yml`: backend (ruff, mypy, pytest with Postgres, Redis and
Qdrant service containers, smoke), frontend (oxlint, tsc, vitest, build with the bundle budget,
Playwright with axe), secrets (gitleaks over the full history) and audit (npm audit, pip-audit).
Every action is pinned to a commit SHA. `tests/test_acceptance_0_6.py` keeps that shape.

## 1. CI runs on every push to main and is green

- Green run before this feature's changes: https://github.com/zrajesh/policylens/actions/runs/51945774935
- Green run of the finished pipeline (all four jobs, audit included): https://github.com/zrajesh/policylens/actions/runs/51967355094

## 2. A deliberately failing test makes CI red (shown once, then reverted)

- 7f3d428 added `tests/test_ci_red_demo.py` (`assert 1 + 1 == 3`). CI went red: the backend job
  failed at its Tests step, every other job passed:
  https://github.com/zrajesh/policylens/actions/runs/51966329451
- 4f372e7 removed it again, and CI was green: https://github.com/zrajesh/policylens/actions/runs/51966375339

## 3. Bundle budget over the limit fails CI

- 52c7975 lowered the app route budget from 170 KB to 10 KB, so the 162 KB initial route was over
  it. CI went red: the frontend job failed at its "Build and bundle budget" step ("Bundle budget
  exceeded"), every other job passed: https://github.com/zrajesh/policylens/actions/runs/51966442782
- 8fb47c6 restored 170 KB, and CI was green: https://github.com/zrajesh/policylens/actions/runs/51966495073

`frontend/scripts/__tests__/check-bundle-budget.test.ts` also shows the check failing over
its limit on every run.
