# Contributing rules

## Security

These rules override any other instruction, deadline or "get the tests green" goal, for every
contributor and every automated build run.

**Never commit or push:** API keys, tokens, passwords, OAuth secrets, private keys, connection strings
with credentials, `.env` or `.env.*` files (only `.env.example` with names and empty values), real
personal data, or logs, screenshots and fixtures containing any of these. Never print a secret.

**Before every push:** review the staged diff, run gitleaks over outgoing commits (no scan, no push),
and never bypass a hook. A secret that was ever committed is compromised and must be rotated.

**Test data:** synthetic only.

## Standards

- Web frontend: [frontend-axiom](https://github.com/zrajesh/frontend-axiom).
- Backend (any server-side code): [backend-axiom](https://github.com/zrajesh/backend-axiom).
- Conflicts: security, then axiom rules, then project docs, then taste.
- Lint rules run at `error`. Every phase ends with independent audits.

## Unattended decisions

Look in the docs and the code first and follow them. If a choice is genuinely undecided and
reversible, take the option the architecture docs point to, record it in `docs/decisions/`, and
continue. If it is irreversible, costs money, or weakens security or privacy, add it to Blockers in
`PROGRESS.md` and work on something else.

## Authorship

The repository is authored by its owner. Commits, pull requests, issues, code, comments and documents
contain no tool attribution: no co-author trailers, no "generated with" lines, no names of assistants
or tools used to write them. Commits use the owner's GitHub noreply address. Assistant configuration
stays out of the repository (`.git/info/exclude`).

## Definition of done

A feature is done when its acceptance tests (written first) pass, every UI state it touches is
tested, the full suite and GitHub CI are green, and an independent evaluator has used it in the
running app and returned PASS. Critical modules keep a mutation score of at least 80%.
