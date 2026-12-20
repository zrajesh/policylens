# Build progress

Status: IN PROGRESS
Lock: 2026-12-20T21:11Z
Last run:
No-progress runs: 0

Status values: `IN PROGRESS`, `WAITING` (stuck or only blocked items remain; needs the owner),
`DONE` (everything verified). A change to `WAITING` or `DONE` on `main` opens a notice issue.

## How this build works

- `features.json` is the source of truth. A feature passes only when the independent evaluator says
  PASS. The builder never sets `passes` and never edits features or acceptance criteria.
- Every run starts with `./init.sh`. If it fails, fixing it comes before any new work.
- Acceptance tests are committed, and fail, before the feature code.
- Every data surface is tested in all states: loading, data, empty, error with retry, refetching.
- A feature is done only with green GitHub CI and an evaluator PASS.
- A feature that fails in three runs is blocked with the reason; the build continues with others.
- Circuit breaker: three runs in a row with no passing feature set Status `WAITING` and stop the
  schedule. Type `/atlas:autobuild` after fixing the cause to resume.
- End of each phase: axiom audits, mutation testing on critical modules, preview walkthrough,
  tag `phase-N-done`.

## Phases

Details and acceptance criteria are in `features.json`.

| Phase | Scope | State |
|---|---|---|
| 0 | Foundation: backend layers, services and database, provider simulators, TypeScript frontend, app shell, CI | not started |
| 1 | MVP (PRD F1–F7): auth, policy library, ingestion, summary card, streamed cited Q&A, viewer, guardrails, privacy center, golden set | not started |
| 2 | Quality: hybrid + rerank, exclusion-aware retrieval, semantic cache, tracing and redaction, feedback | not started |
| 3 | Claims: claim readiness, bill check, compare, Hindi, ops console | not started |
| 4 | Launch readiness: notifications, security hardening, load tests, deployment configuration, final verification | not started |

Out of scope for this build: F14 medical report explainer (needs a separate safety review), passkeys.

## In progress

- 0.2 Local services and database (run of 2026-12-20 21:10Z)

## Run log

| Date (UTC) | Features | Result |
|---|---|---|

## Blockers

None.
